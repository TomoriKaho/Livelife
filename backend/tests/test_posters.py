"""Poster OCR and semantic correctness have independent fixtures and failure gates."""

import asyncio
import io
import json
from dataclasses import replace
from uuid import UUID

import pytest
from sqlalchemy import func, select
from test_content_processing import setup as processing_setup  # noqa: F401

from app.db.models import (
    ActivitySource,
    InformationRecord,
    PosterAsset,
    PosterSource,
    ProcessingAttempt,
)
from app.services.content.posters.contracts import PosterLimits
from app.services.content.posters.recognition import RecognitionModel
from app.services.content.posters.semantic import PosterModel, compose, locate
from app.services.content.posters.service import PosterService
from app.services.content.posters.storage import ImageStore
from app.services.content.processing.model import Limits, ModelFailure
from app.services.ingestion.poster_images import ImageError, allowed_url, download_image

LINES = ["校园星空讲座", "时间：2026年11月20日 19:00", "地点：北京大学图书馆"]
TEXT = "\n".join(LINES) + "\n"


def recognition():
    return {
        "lines": [
            {
                "text": text,
                "confidence": 0.99,
                "box": [
                    [10, 10 + i * 60],
                    [550, 10 + i * 60],
                    [550, 50 + i * 60],
                    [10, 50 + i * 60],
                ],
            }
            for i, text in enumerate(LINES)
        ],
        "qr_codes": [],
        "elapsed_seconds": 0.2,
    }


def selection():
    return {
        "decision": "complete",
        "reason": "正文仅邀请，图片时间地点明确且无冲突",
        "removed": [],
        "events": [
            {
                "previous_activity_id": None,
                "identity_reason": "海报单场活动",
                "group_key": "lecture",
                "title": {"value": LINES[0], "quote": LINES[0]},
                "body_quote": TEXT,
                "activity_date": {"value": "2026年11月20日", "quote": LINES[1]},
                "activity_start_at": {"value": "19:00", "quote": LINES[1]},
                "activity_location": {"quote": LINES[2]},
            }
        ],
    }


class FakeOCR(RecognitionModel):
    configured = True

    def __init__(self, store):
        self.store, self.calls, self.failure = store, 0, None
        self.timeout, self.configured, self.identity = 2, True, "fixture-ocr-v1"
        self.limits = Limits(requests_per_minute=100, daily_tokens=1_000_000)
        self.output = recognition()

    async def extract(self, source):
        self.calls += 1
        if self.failure:
            raise ModelFailure(self.failure)
        return json.dumps(self.output), {"images": 1}


class FakeAgent(PosterModel):
    def __init__(self, store):
        # No environment credentials or network calls in fixture tests.
        self.store, self.calls = store, 0
        self.timeout, self.configured = 2, True
        self.name, self.identity = "fixture-agent", "fixture-agent-v1"
        self.limits = Limits(requests_per_minute=100, daily_tokens=10_000_000)
        self.output = selection()

    async def extract(self, source):
        self.verify(source)
        self.calls += 1
        return json.dumps(self.output), {"total_tokens": 100}


@pytest.fixture
def posters(request, tmp_path):
    Image = pytest.importorskip("PIL.Image", reason="install posters dependency group")
    old, _, original = request.getfixturevalue("processing_setup")
    path = tmp_path / "poster.png"
    Image.new("RGB", (600, 800), "white").save(path)
    store = ImageStore(old.sessions, root=tmp_path / "media")
    ocr, agent = FakeOCR(store), FakeAgent(store)
    service = PosterService(store, recognition_model=ocr, semantic_model=agent)
    packet = {
        "article": {
            **original.model_dump(
                mode="json",
                exclude={
                    "raw_payload",
                    "activity_location",
                    "place_id",
                    "activity_date",
                    "activity_end_date",
                    "activity_all_day",
                    "activity_start_at",
                    "activity_end_at",
                    "registration_deadline_at",
                },
            ),
            "title": "校园活动公告",
            "content": "欢迎参加校园活动。",
        },
        "images": [{"path": str(path), "authorization": "synthetic test fixture"}],
    }
    return service, ocr, agent, packet


def submit(fixture):
    service, _, _, packet = fixture
    return asyncio.run(service.submit(packet))


def test_ocr_and_semantics_keep_pixel_evidence_and_reuse_independently(posters):
    service, ocr, agent, packet = posters
    manifest = submit(posters)
    outcome = asyncio.run(service.run(manifest))
    assert outcome["status"] == "published", outcome
    assert (ocr.calls, agent.calls) == (1, 1)
    proof = outcome["job"]["result"]["media_evidence"][".events.0.activity_date.quote"]
    assert proof["origins"][0]["kind"] == "image"
    assert proof["origins"][0]["box"] == recognition()["lines"][1]["box"]
    with service.store.sessions() as session:
        link = session.scalar(select(ActivitySource))
        assert link.evidence["media_evidence"]
        assert session.scalar(select(func.count()).select_from(InformationRecord)) == 2
        assert session.scalar(select(func.count()).select_from(PosterAsset)) == 1
        assert session.scalar(select(func.count()).select_from(PosterSource)) == 1
    assert asyncio.run(service.submit(packet)) == manifest
    assert asyncio.run(service.run(manifest))["status"] == "published"
    assert (ocr.calls, agent.calls) == (1, 1)


@pytest.mark.parametrize("failure", ["low_score", "no_text", "unresolved_qr", "mentioned_qr"])
def test_bad_recognition_never_calls_agent_or_publishes(posters, failure):
    service, ocr, agent, _ = posters
    if failure == "low_score":
        ocr.output["lines"][1]["confidence"] = 0.4
    elif failure == "no_text":
        ocr.output["lines"] = []
    elif failure == "mentioned_qr":
        ocr.output["lines"][0]["text"] += "扫码报名"
    else:
        ocr.output["qr_codes"] = [
            {"payload": None, "kind": "unresolved", "box": [[1, 1], [20, 1], [20, 20], [1, 20]]}
        ]
    outcome = asyncio.run(service.run(submit(posters)))
    assert outcome["status"] == "blocked" and agent.calls == 0
    assert outcome["recognitions"][0]["result"]["blocking_reasons"]


def test_explicit_retry_is_charged_and_preserves_attempts(posters):
    service, ocr, agent, _ = posters
    ocr.failure = "ocr_worker_failed"
    manifest = submit(posters)
    assert asyncio.run(service.run(manifest))["status"] == "blocked"
    assert asyncio.run(service.run(manifest))["status"] == "blocked"
    assert ocr.calls == 1
    ocr.failure = None
    assert asyncio.run(service.run(manifest, retry=True))["status"] == "published"
    with service.store.sessions() as session:
        attempts = session.scalars(
            select(ProcessingAttempt).where(
                ProcessingAttempt.job_id == UUID(manifest["recognition_jobs"][0])
            )
        ).all()
        assert len(attempts) == 2 and attempts[0].reserved_tokens == 0
        assert {a.error for a in attempts} == {None, "ocr_worker_failed"}


def test_daily_image_budget_is_persistent(posters):
    service, ocr, agent, _ = posters
    service.store.limits = replace(service.store.limits, daily_images=1)
    ocr.failure = "ocr_worker_failed"
    manifest = submit(posters)
    asyncio.run(service.run(manifest))
    outcome = asyncio.run(service.run(manifest, retry=True))
    assert outcome["recognitions"][0]["error"] == "image_budget_exhausted"
    assert ocr.calls == 1 and agent.calls == 0


def test_ocr_version_changes_task_and_original_delete_blocks_reuse(posters):
    service, ocr, _, packet = posters
    first = submit(posters)
    ocr.identity = "fixture-ocr-v2"
    second = asyncio.run(service.submit(packet))
    assert first["recognition_jobs"] != second["recognition_jobs"]
    assert first["observations"] == second["observations"]
    with service.store.sessions() as session:
        sha = session.scalar(select(PosterAsset.sha256))
    service.store.delete(sha, reason="synthetic original retention ended")
    with pytest.raises(ImageError, match="image_explicitly_deleted"):
        asyncio.run(service.submit(packet))
    assert not service.store.path(sha).exists()


def test_normal_text_worker_cannot_discard_existing_image_sources(posters):
    from app.services.content.splitting.service import SplitProcessor

    service, _, agent, packet = posters
    assert asyncio.run(service.run(submit(posters)))["status"] == "published"
    from app.schemas.information import InformationInput

    with pytest.raises(RuntimeError, match="poster_source_requires_image_workflow"):
        SplitProcessor(service.store.sessions, agent).submit(
            InformationInput.model_validate(packet["article"])
        )


def test_new_recognition_reconciles_existing_activity_without_duplicate(posters):
    service, ocr, agent, packet = posters
    first = asyncio.run(service.run(submit(posters)))
    activity = first["job"]["review"]["activity_ids"][0]
    agent.output["events"][0]["previous_activity_id"] = activity
    ocr.identity = "fixture-ocr-v2"
    second = asyncio.run(service.run(submit(posters)))
    assert second["status"] == "published", second
    assert first["job"]["id"] != second["job"]["id"]
    assert second["job"]["review"]["activity_ids"] == [activity]
    assert second["job"]["review"]["revision"] == 2


def test_native_timeout_terminates_only_its_child(tmp_path, monkeypatch):
    from app.services.content.posters.recognition import child

    class Process:
        returncode = None
        killed = False

        async def wait(self):
            if not self.killed:
                await asyncio.sleep(60)
            return self.returncode

        def kill(self):
            self.killed = True
            self.returncode = -1

    process = Process()

    async def create(*args, **kwargs):
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create)
    with pytest.raises(TimeoutError):
        asyncio.run(child("recognize", tmp_path, timeout=0.01, image=tmp_path / "fixture"))
    assert process.killed


def test_official_event_suffix_normalizes_without_losing_image_evidence(posters):
    service, _, _, packet = posters
    packet["article"]["platform"] = "pku_library"
    packet["article"]["source_id"] = "article:event:1"
    result = asyncio.run(service.run(submit(posters)))
    assert result["status"] == "published", result
    assert result["job"]["source"]["source_id"] == "article"


def test_generic_publish_cannot_bypass_poster_validation(posters):
    from app.services.content.processing.service import ProcessingError, Processor

    service, _, _, _ = posters
    manifest = submit(posters)
    identity = UUID(manifest["recognition_jobs"][0])
    asyncio.run(service.ocr.process(identity))
    gate = service.ocr.get(identity)["review_gate"]
    assert gate["recognition_ready"] and not gate["eligible_for_confirmation"]
    with pytest.raises(ProcessingError, match="automatic_split_workflow_required"):
        Processor(service.store.sessions).publish(identity, reviewed_by="fixture", reason="fixture")


def test_fact_matching_source_title_is_still_mapped_to_image(posters):
    service, _, _, packet = posters
    packet["article"]["title"] = LINES[1]
    result = asyncio.run(service.run(submit(posters)))
    assert result["status"] == "published", result
    proof = result["job"]["result"]["media_evidence"][".events.0.activity_date.quote"]
    assert proof["origins"][0]["kind"] == "image"


def test_old_manifest_obeys_tightened_resource_limits_before_model(posters):
    service, ocr, agent, _ = posters
    manifest = submit(posters)
    service.store.limits = replace(service.store.limits, max_pixels=100)
    with pytest.raises(ImageError, match="stored_image_exceeds_current_limits"):
        asyncio.run(service.run(manifest))
    assert ocr.calls == agent.calls == 0


def test_mixed_manifest_rejected_before_recognition_budget(posters):
    service, ocr, agent, packet = posters
    first = submit(posters)
    packet["article"]["source_id"] = "other-article"
    second = submit(posters)
    first["observations"].extend(second["observations"])
    first["recognition_jobs"].extend(second["recognition_jobs"])
    with pytest.raises(ValueError, match="mixed_or_duplicate"):
        asyncio.run(service.run(first))
    assert ocr.calls == agent.calls == 0


@pytest.mark.parametrize(
    "manifest",
    [
        None,
        [],
        {},
        {"schema": "poster-manifest-v1"},
        {"schema": "poster-manifest-v1", "observations": ["a" * 64], "recognition_jobs": [123]},
        {
            "schema": "poster-manifest-v1",
            "observations": ["bad"],
            "recognition_jobs": ["00000000-0000-0000-0000-000000000000"],
        },
        {"schema": "poster-manifest-v1", "observations": [], "recognition_jobs": []},
    ],
)
def test_invalid_manifest_is_rejected_before_any_recognition(posters, manifest):
    from pydantic import ValidationError

    service, ocr, agent, _ = posters
    with pytest.raises(ValidationError):
        asyncio.run(service.run(manifest))
    assert ocr.calls == agent.calls == 0


def test_cli_rejects_invalid_manifest_without_echoing_input(posters, tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    from app.services.content.posters import __main__ as cli

    service, ocr, agent, _ = posters
    path = tmp_path / "invalid.json"
    path.write_text('{"schema":"private-input-marker"}', encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["posters", "run", str(path)])
    monkeypatch.setattr(
        cli.Database,
        "from_environment",
        lambda: SimpleNamespace(session_factory=service.store.sessions, close=lambda: None),
    )
    monkeypatch.setattr(cli, "PosterService", lambda store: service)
    assert cli.main() == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out)["error"] == "invalid_poster_input"
    assert "private-input-marker" not in captured.out and not captured.err
    assert ocr.calls == agent.calls == 0


def test_remote_cache_avoids_repeat_downloads_and_refresh_is_explicit(posters, monkeypatch):
    service, _, _, packet = posters
    data = open(packet["images"][0]["path"], "rb").read()
    calls = []

    async def download(*args, **kwargs):
        calls.append(args[0])
        return data

    monkeypatch.setattr("app.services.content.posters.storage.download_image", download)
    service.store.hosts = {"images.pku.edu.cn"}
    packet["images"][0].pop("path")
    packet["images"][0]["url"] = "https://images.pku.edu.cn/poster.png"
    first = submit(posters)
    assert submit(posters) == first
    assert len(calls) == 1
    asyncio.run(service.submit(packet, refresh=True))
    assert len(calls) == 2


@pytest.mark.parametrize("case", ["redirect", "length", "compressed", "stream"])
def test_downloader_pins_tls_and_bounds_responses(monkeypatch, case):
    import httpx

    client_class = httpx.AsyncClient
    requests = []

    class Chunks(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"123456"
            yield b"123456"

    def handle(request):
        requests.append(request)
        assert request.url.host == "8.8.8.8"
        assert request.headers["host"] == "images.pku.edu.cn"
        assert request.extensions["sni_hostname"] == "images.pku.edu.cn"
        if case == "redirect":
            return httpx.Response(302, headers={"location": "https://private.example/x"})
        if case == "length":
            return httpx.Response(200, headers={"content-length": "11"}, content=b"x")
        if case == "compressed":
            return httpx.Response(200, headers={"content-encoding": "gzip"}, stream=Chunks())
        return httpx.Response(200, stream=Chunks())

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: client_class(**kwargs, transport=httpx.MockTransport(handle)),
    )
    monkeypatch.setattr("socket.getaddrinfo", lambda *args, **kw: [(2, 1, 6, "", ("8.8.8.8", 443))])
    with pytest.raises(ImageError):
        asyncio.run(
            download_image("https://images.pku.edu.cn/x", hosts={"images.pku.edu.cn"}, max_bytes=10)
        )
    assert len(requests) == 1


def test_real_qr_decoder_extracts_without_opening_url():
    cv2 = pytest.importorskip("cv2", reason="install posters dependency group")
    np = pytest.importorskip("numpy")
    from app.services.content.posters.worker import decode_qr

    payload = "https://example.invalid/passive-only"
    pixels = cv2.QRCodeEncoder_create().encode(payload)
    pixels = cv2.resize(
        np.pad(pixels, 4, constant_values=255), None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST
    )
    result = decode_qr(pixels)
    assert len(result) == 1
    assert result[0]["payload"] == payload and result[0]["kind"] == "url"


def test_real_postgres_poster_storage_cache_publication_and_tombstone(tmp_path, request):
    if not request.config.getoption("--local-postgres"):
        pytest.skip("enable --local-postgres for real poster persistence")
    Image = pytest.importorskip("PIL.Image")
    from app.db.local import local_database
    from app.db.session import Database

    with local_database(tmp_path / "poster-postgres") as url:
        db = Database(url)
        try:
            path = tmp_path / "pg-poster.png"
            Image.new("RGB", (600, 800), "white").save(path)
            store = ImageStore(db.session_factory, root=tmp_path / "pg-media")
            ocr, agent = FakeOCR(store), FakeAgent(store)
            service = PosterService(store, recognition_model=ocr, semantic_model=agent)
            packet = {
                "article": {
                    "platform": "manual",
                    "source_id": "pg-poster",
                    "title": "校园活动公告",
                    "source_url": "https://example.org/poster",
                },
                "images": [{"path": str(path), "authorization": "synthetic postgres fixture"}],
            }
            manifest = asyncio.run(service.submit(packet))
            assert asyncio.run(service.run(manifest))["status"] == "published"
            assert asyncio.run(service.submit(packet)) == manifest
            assert asyncio.run(service.run(manifest))["status"] == "published"
            assert (ocr.calls, agent.calls) == (1, 1)
            with db.session_factory() as session:
                sha = session.scalar(select(PosterAsset.sha256))
            store.delete(sha, reason="synthetic retention ended")
            with pytest.raises(ImageError, match="explicitly_deleted"):
                asyncio.run(service.submit(packet))
            assert not store.path(sha).exists()
        finally:
            db.close()


@pytest.mark.parametrize("body", ["时间：2026年11月21日 19:00", "地点：其他楼宇"])
def test_body_image_conflicts_block_even_if_agent_says_complete(posters, body):
    service, _, _, packet = posters
    packet["article"]["content"] = body
    result = asyncio.run(service.run(submit(posters)))
    assert result["status"] == "needs_review"
    assert result["job"]["result"]["blocked"] == "poster_body_image_conflict"
    with service.store.sessions() as session:
        assert session.scalar(select(func.count()).select_from(InformationRecord)) == 0


def test_more_specific_poster_location_is_compatible_but_different_room_is_not(posters):
    from app.services.content.posters.semantic import conflicting_facts, labeled_facts

    service, _, _, packet = posters
    packet["article"]["content"] = "地点：图书馆"
    assert asyncio.run(service.run(submit(posters)))["status"] == "published"
    assert conflicting_facts(
        labeled_facts("地点：第二教学楼101"), labeled_facts("地点：第二教学楼1010")
    )


def test_body_and_image_cannot_be_concatenated_into_a_fact(posters):
    service, _, agent, _ = posters
    manifest = submit(posters)
    asyncio.run(service.ocr.process(UUID(manifest["recognition_jobs"][0])))
    source = compose(service.store, manifest["observations"], manifest["recognition_jobs"])
    assert locate(source, "欢迎参加校园活动。")["origins"][0]["kind"] == "body"
    with pytest.raises(ValueError, match="poster_fact_origin"):
        locate(source, source.content)
    corrupted = source.model_copy(update={"content": source.content + "假的时间"})
    with pytest.raises(ValueError, match="poster_input_evidence_changed"):
        service.semantic.submit(corrupted)


def test_manual_correction_creates_audited_new_recognition(posters):
    service, ocr, agent, _ = posters
    manifest = submit(posters)
    ocr.output["lines"][0]["confidence"] = 0.1
    asyncio.run(service.run(manifest))
    old = UUID(manifest["recognition_jobs"][0])
    replacement = service.ocr.fallback(
        old, recognition(), actor="fixture", reason="compared text and coordinates with original"
    )
    assert replacement != old
    assert service.ocr.get(replacement)["review"]["parent_job_id"] == str(old)
    manifest["recognition_jobs"][0] = str(replacement)
    assert asyncio.run(service.run(manifest))["status"] == "published"
    assert ocr.calls == 1 and agent.calls == 1


@pytest.mark.parametrize(
    "url",
    [
        "http://public.example/x",
        "https://user:pw@public.example/x",
        "https://public.example:8080/x",
        "https://other.example/x",
        "https://public.example/x#fragment",
    ],
)
def test_acquisition_url_boundary(url):
    with pytest.raises(ImageError):
        allowed_url(url, {"public.example"})


def test_private_dns_is_rejected_before_any_http_request(monkeypatch):
    monkeypatch.setattr(
        "socket.getaddrinfo", lambda *args, **kw: [(2, 1, 6, "", ("127.0.0.1", 443))]
    )
    with pytest.raises(ImageError, match="image_address_not_public"):
        asyncio.run(
            download_image("https://public.example/x", hosts={"public.example"}, max_bytes=100)
        )


def test_format_bytes_pixels_and_corruption_limits(posters):
    service, _, _, _ = posters
    Image = pytest.importorskip("PIL.Image")
    with pytest.raises(ImageError, match="unsupported|invalid"):
        service.store.inspect(b"<svg></svg>")
    service.store.limits = replace(PosterLimits(), max_bytes=10)
    with pytest.raises(ImageError, match="image_too_large"):
        service.store.inspect(b"x" * 11)
    service.store.limits = replace(PosterLimits(), max_pixels=100)
    file = io.BytesIO()
    Image.new("RGB", (100, 100)).save(file, format="PNG")
    with pytest.raises(ImageError, match="dimensions"):
        service.store.inspect(file.getvalue())


def test_qr_evidence_stays_passive_and_date_only_stays_unknown(posters):
    service, ocr, agent, _ = posters
    # There is no network transport in this path, including a private-address QR.
    qr = "http://127.0.0.1/should-never-be-requested"
    ocr.output["qr_codes"] = [
        {"payload": qr, "kind": "url", "box": [[1, 1], [50, 1], [50, 50], [1, 50]]}
    ]
    ocr.output["lines"][1]["text"] = "时间：2026年11月20日"
    event = agent.output["events"][0]
    event["body_quote"] = TEXT.replace(" 19:00", "")
    event["activity_start_at"] = None
    event["activity_date"]["quote"] = "时间：2026年11月20日"
    result = asyncio.run(service.run(submit(posters)))
    assert result["status"] == "published", result
    proposed = result["job"]["result"]["events"][0]["proposed"]
    assert proposed["activity_date"] == "2026-11-20"
    assert proposed["activity_start_at"] is None and not proposed["activity_all_day"]
