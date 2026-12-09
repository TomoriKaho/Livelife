import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select, update
from test_favorites import database as database_fixture
from test_favorites import migrate
from test_personalization import Model, seed

from app.capability_status import inspect_database, main
from app.db.models import ContentClassification, InformationRecord, ProcessingJob
from app.services.recommendations.classification import classify
from app.services.retrieval.config import RetrievalSettings

database = database_fixture


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_mismatch_stops_before_reading_business_tables():
    engine = create_engine("sqlite://")
    with engine.connect() as connection:
        result = inspect_database(connection, RetrievalSettings())
    assert set(result) == {"migrations"}
    assert result["migrations"]["status"] == "mismatch"


@pytest.mark.anyio
async def test_counts_only_current_eligible_work_and_sanitizes_errors(database):
    item = seed(database, title="不要出现在巡检的文章标题")
    seed(database, platform="demo")
    model = Model()
    with database.session_factory() as session:
        await classify(database.session_factory, session.get(InformationRecord, item.id), model)

    def inspect():
        with database.engine.connect() as connection:
            return inspect_database(connection, RetrievalSettings(mode="hybrid"))

    result = inspect()
    assert result["classification"]["current"] == 1
    assert result["classification"]["pending"] == 0
    assert result["vector_index"]["status"] == "behind"
    assert result["content"]["latest_fetched_at"]
    with database.session_factory.begin() as session:
        session.delete(session.get(ContentClassification, item.id))
        job = session.scalar(select(ProcessingJob))
        job.status, job.error = "failed", "budget_exhausted"
    assert inspect()["classification"]["failed"] == {"processing_quota": 1}
    for code, category in (("model_unavailable", "model"), ("private error text", "other")):
        with database.session_factory.begin() as session:
            session.execute(update(ProcessingJob).values(error=code))
        report = inspect()
        assert report["classification"]["failed"] == {category: 1}
        assert code not in json.dumps(report, ensure_ascii=False)
        assert "不要出现在" not in json.dumps(report, ensure_ascii=False)
    with database.session_factory.begin() as session:
        session.get(InformationRecord, item.id).content += "更新"
    assert inspect()["classification"]["failed"] == {}


@pytest.mark.skipif(
    sys.platform != "linux",
    reason="course-host inspection requires Linux (fcntl and release bin/python layout)",
)
def test_inspects_already_running_pg_without_waking_a_stopped_cluster(tmp_path, request):
    if not request.config.getoption("--local-postgres"):
        pytest.skip("requires --local-postgres")
    from pgembed import get_server

    commit = "a" * 40
    branch_hash = hashlib.sha256(b"main").hexdigest()[:32]
    state = tmp_path / f"databases/branch-{branch_hash}"
    state.mkdir(parents=True)
    (state / "initialized.json").write_text("{}")
    pgdata = state / "postgres"
    release = tmp_path / f"releases/be-{commit}-{branch_hash}"
    release_backend = release / "backend"
    release_backend.mkdir(parents=True)
    checkout = Path(__file__).resolve().parents[1]
    for name in ("alembic.ini", "migrations"):
        (release_backend / name).symlink_to(checkout / name)
    (release / ".venv").symlink_to(sys.prefix, target_is_directory=True)
    (release / "release.json").write_text(
        json.dumps(
            {
                "sha": commit,
                "database": {
                    "id": state.name,
                    "branch": "main",
                    "source": None,
                    "source_branch": None,
                },
            }
        )
    )
    with get_server(pgdata, cleanup_mode="stop") as server:
        engine = create_engine(
            server.get_uri(database="postgres").replace("postgresql://", "postgresql+psycopg://", 1)
        )
        try:
            migrate(engine)
            probe = subprocess.run(
                [
                    sys.executable,
                    str(checkout.parent / "deploy/check-main.py"),
                    "--course-root",
                    str(tmp_path),
                    "--expected-backend-sha",
                    commit,
                    "--worker-program",
                    "test-worker",
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            assert probe.returncode == 1  # No workers or public content in this fixture.
            report = json.loads(probe.stdout)
            assert report["migrations"]["status"] == "ok"
            assert report["classification"]["status"] == "empty"
            assert report["chat_configuration"]["status"] == "not_configured"
        finally:
            engine.dispose()
    with pytest.raises(FileNotFoundError):
        main(pgdata)
