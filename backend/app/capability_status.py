"""Read-only business checks run by the main deployment inspector in the release venv."""

import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import URL, create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from app.db.models import (
    ContentClassification,
    ContentProcessingLink,
    InformationRecord,
    ProcessingJob,
)
from app.services.recommendations.classification import VERSION, fingerprint
from app.services.recommendations.service import eligible_statement
from app.services.retrieval.config import get_retrieval_settings
from app.services.retrieval.maintenance import status as index_status


def classification_status(session, now):
    stored, link, job = ContentClassification, ContentProcessingLink, ProcessingJob
    # Project only public evidence and scalar diagnostics, never load job inputs or account data.
    query = (
        eligible_statement(now, all_articles=True)
        .outerjoin(stored, stored.information_id == InformationRecord.id)
        .outerjoin(link, link.information_id == InformationRecord.id)
        .outerjoin(job, job.id == link.job_id)
        .with_only_columns(
            InformationRecord.title,
            InformationRecord.content,
            stored.fingerprint,
            stored.result["version"].as_string().label("version"),
            stored.updated_at,
            link.fingerprint.label("linked"),
            job.version.label("job_version"),
            job.status,
            job.error,
        )
    )
    pending = current = 0
    latest = None
    failures = Counter()
    for row in session.execute(query):
        signature = fingerprint(row)
        if row.fingerprint == signature and row.version == VERSION:
            current += 1
            latest = max(latest, row.updated_at) if latest else row.updated_at
            continue
        pending += 1
        if row.linked == signature and row.job_version == VERSION and row.status == "failed":
            # Only fixed categories can enter the report, never upstream/job error strings.
            if row.error in {"budget_exhausted", "rate_limited"}:
                failures["processing_quota"] += 1
            elif row.error in {
                "model_timeout",
                "model_unavailable",
                "model_rate_limited",
                "model_not_configured",
            }:
                failures["model"] += 1
            else:
                failures["other"] += 1
    return {
        "status": "backlog" if pending else ("ok" if current else "empty"),
        "current": current,
        "pending": pending,
        "failed": dict(failures),
        "latest_classified_at": latest.isoformat() if latest else None,
    }


def schema_heads(config_path):
    return sorted(ScriptDirectory.from_config(Config(str(config_path))).get_heads())


def inspect_database(connection, settings, release_config=None):
    inspector_config = Path(__file__).resolve().parents[1] / "alembic.ini"
    expected = schema_heads(release_config or inspector_config)
    actual = sorted(MigrationContext.configure(connection).get_current_heads())
    report = {
        "migrations": {
            "status": "ok" if expected == actual else "mismatch",
            "expected": expected,
            "actual": actual,
        }
    }
    if not actual or expected != actual:
        return report
    if schema_heads(inspector_config) != expected:
        report["database_checks"] = {"status": "inspector_schema_mismatch"}
        return report
    factory = sessionmaker(bind=connection)
    with factory() as session:
        latest = session.scalar(
            select(func.max(InformationRecord.fetched_at)).where(
                InformationRecord.available.is_(True), InformationRecord.platform != "demo"
            )
        )
        report["content"] = {
            "status": "ok" if latest else "empty",
            "latest_fetched_at": latest.isoformat() if latest else None,
        }
        report["classification"] = classification_status(session, datetime.now(UTC))
    if settings.mode == "hybrid":
        counts = index_status(factory, settings)
        stale = any(
            counts[key] for key in ("missing_states", "pending", "failed", "missing_chunks")
        )
        report["vector_index"] = {
            **counts,
            "status": "behind" if stale else ("ok" if counts["records"] else "empty"),
        }
    else:
        report["vector_index"] = {"status": "keyword_configured"}
    return report


def main(pgdata, release_config=None):
    # Never acquire pgembed handles here: opening a handle can start a stopped server.
    lines = (pgdata / "postmaster.pid").read_text().splitlines()
    if Path(lines[1]).resolve() != pgdata.resolve() or lines[7].strip() != "ready":
        raise ValueError("target cluster is not ready")
    port = int(lines[3])
    socket_dir = lines[4].split(",")[0].strip()
    url = URL.create(
        "postgresql+psycopg",
        username="postgres",
        database="postgres",
        host=None if socket_dir else "127.0.0.1",
        port=port,
        query={"host": socket_dir} if socket_dir else {},
    )
    engine = create_engine(
        url,
        connect_args={
            "connect_timeout": 4,
            "options": "-c default_transaction_read_only=on -c statement_timeout=12000",
        },
    )
    try:
        with engine.connect() as connection:
            connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            if Path(connection.scalar(text("SHOW data_directory"))).resolve() != pgdata.resolve():
                raise ValueError("unexpected target cluster")
            return inspect_database(connection, get_retrieval_settings(), release_config)
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        print(json.dumps(main(Path(sys.argv[1]), Path(sys.argv[2]))))
    except Exception:
        # Connection exceptions can contain a DSN. The operator sees a fixed diagnostic.
        print('{"database_checks":{"status":"unavailable"}}')
        sys.exit(1)
