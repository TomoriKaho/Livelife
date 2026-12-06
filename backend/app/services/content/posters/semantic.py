"""Rebuild evidence from persisted observations; body and image quotes retain distinct origins."""

import json
import re
import unicodedata
from uuid import UUID

from sqlalchemy import select

from app.db.models import PosterAsset, PosterSource, ProcessingJob
from app.schemas.information import InformationInput
from app.services.content.posters.contracts import Recognition
from app.services.content.processing.schemas import EvidenceError
from app.services.content.processing.service import digest
from app.services.content.splitting.contract import validate_split
from app.services.content.splitting.model import SplitModel
from app.services.content.splitting.service import SplitProcessor
from app.services.content.splitting.storage import normalize_source
from app.services.ingestion.poster_images import ImageError


def compose(store, observations, jobs):
    if not 1 <= len(observations) <= 4 or len(observations) != len(jobs):
        raise EvidenceError("invalid_poster_manifest")
    pieces, origins, images = [], [], []
    article = None
    seen = set()
    with store.sessions() as session:
        for key, identity in zip(observations, jobs):
            observation = session.get(PosterSource, key)
            job = session.get(ProcessingJob, UUID(str(identity)))
            if (
                observation is None
                or job is None
                or job.version not in {"poster-recognition-v1", "poster-manual-v1"}
            ):
                raise EvidenceError("recognition_not_found")
            sha = observation.asset_sha256
            if (
                job.source["source_id"] != sha
                or job.status != "needs_review"
                or not job.result
                or job.result.get("blocking_reasons")
            ):
                raise EvidenceError("recognition_not_eligible")
            store.read(sha)
            if article is None:
                article = observation.source
                pieces.append(article["content"])
                if article["content"]:
                    origins.append({"kind": "body", "start": 0, "end": len(article["content"])})
            elif {k: v for k, v in article.items() if k != "fetched_at"} != {
                k: v for k, v in observation.source.items() if k != "fetched_at"
            }:
                raise EvidenceError("mixed_poster_articles")
            if sha in seen:
                raise EvidenceError("duplicate_image_in_manifest")
            seen.add(sha)
            recognized = Recognition.model_validate(job.result["recognition"])
            asset = job.source["raw_payload"]["asset"]
            if recognized.checked(asset["width"], asset["height"], store.limits):
                raise EvidenceError("recognition_quality_blocked")
            image = {
                "sha256": sha,
                "observation": key,
                "recognition_job": str(job.id),
                "recognition_hash": digest(job.result),
                "lines": [],
                "qr_codes": [],
            }
            pieces.append(f"\n\n【海报 {len(images) + 1}】\n")
            for index, line in enumerate(recognized.lines):
                start = sum(len(piece) for piece in pieces)
                pieces.append(line.text + "\n")
                evidence = {
                    "kind": "image",
                    "sha256": sha,
                    "recognition_job": str(job.id),
                    "line": index,
                    "start": start,
                    "end": start + len(line.text),
                    "box": line.box,
                    "confidence": line.confidence,
                }
                origins.append(evidence)
                image["lines"].append(evidence)
            for index, qr in enumerate(recognized.qr_codes):
                # Non-URL payloads remain audit data; never promote commands to links.
                if qr.kind != "url":
                    continue
                pieces.append("【二维码内容，仅提取未访问】\n")
                start = sum(len(piece) for piece in pieces)
                pieces.append(qr.payload + "\n")
                evidence = {
                    "kind": "qr",
                    "sha256": sha,
                    "recognition_job": str(job.id),
                    "qr": index,
                    "start": start,
                    "end": start + len(qr.payload),
                    "box": qr.box,
                }
                origins.append(evidence)
                image["qr_codes"].append(evidence)
            images.append(image)
    text = "".join(pieces)
    if len(text) > 40000:
        raise EvidenceError("poster_text_too_large")
    source = InformationInput.model_validate(
        {
            **article,
            "content": text,
            "raw_payload": {
                "poster_evidence": {
                    "schema": "poster-evidence-v1",
                    "body": article["content"],
                    "observations": observations,
                    "recognition_jobs": [str(j) for j in jobs],
                    "images": images,
                    "origins": origins,
                }
            },
        }
    )
    return normalize_source(source).model_copy(update={"raw_payload": source.raw_payload})


def quotes(value, path=""):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "body_quote":
                continue  # Context may span documents; individual facts may not.
            if key == "quote" or key.endswith("_quote"):
                if child:
                    yield path + "." + key, child
            elif key.endswith("_quotes"):
                for i, quote in enumerate(child):
                    yield f"{path}.{key}.{i}", quote
            else:
                yield from quotes(child, path + "." + key)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from quotes(child, path + "." + str(i))


def locate(source, quote, *, allow_title=False):
    if allow_title and quote == source.title:
        return {"kind": "source_title", "quote": quote}
    matches = list(re.finditer(re.escape(quote), source.content))
    origins = source.raw_payload["poster_evidence"]["origins"]
    candidates = []
    for match in matches:
        touched = [o for o in origins if o["start"] < match.end() and o["end"] > match.start()]
        if not touched:
            continue
        kinds = {(o["kind"], o.get("sha256")) for o in touched}
        # Multiline OCR evidence is allowed only within one image, without headers/QR mixing.
        if (
            len(kinds) == 1
            and touched[0]["start"] <= match.start()
            and touched[-1]["end"] >= match.end()
        ):
            candidates.append(
                {"quote": quote, "source_span": [match.start(), match.end()], "origins": touched}
            )
    if len(candidates) != 1:
        raise EvidenceError("poster_fact_origin_ambiguous_or_crossed")
    return candidates[0]


def labeled_facts(text):
    facts = {"dates": set(), "clocks": set(), "locations": set()}
    for line in unicodedata.normalize("NFKC", text).splitlines():
        match = re.match(r"\s*(?:活动)?(时间|日期|地点)\s*[:：]\s*(.+)", line)
        if not match:
            continue
        label, value = match.groups()
        if label == "地点":
            facts["locations"].add("".join(value.split()))
        else:
            facts["dates"].update(
                tuple(map(int, v))
                for v in re.findall(r"(\d{4})[年./-](\d{1,2})[月./-](\d{1,2})", value)
            )
            facts["clocks"].update(
                tuple(map(int, v)) for v in re.findall(r"(\d{1,2}):(\d{2})", value)
            )
    return facts


def conflicting_facts(body, image):
    if any(
        body[key] and image[key] and body[key].isdisjoint(image[key]) for key in ("dates", "clocks")
    ):
        return True
    # A building-only body and a more specific poster room are compatible.
    # Preserve numeric boundaries: room 101 is not room 1010.
    return bool(body["locations"] and image["locations"]) and not any(
        re.search(r"(?<!\d)" + re.escape(first) + r"(?!\d)", second)
        or re.search(r"(?<!\d)" + re.escape(second) + r"(?!\d)", first)
        for first in body["locations"]
        for second in image["locations"]
    )


class PosterModel(SplitModel):
    version = "poster-activities-v1"

    def __init__(self, store, settings=None, limits=None):
        super().__init__(settings, limits)
        self.store = store

    def verify(self, source):
        media = source.raw_payload["poster_evidence"]
        try:
            rebuilt = compose(self.store, media["observations"], media["recognition_jobs"])
        except ImageError as error:
            raise EvidenceError(str(error)) from error
        if (
            source.content != rebuilt.content
            or media != rebuilt.raw_payload["poster_evidence"]
            or any(
                getattr(source, key) != getattr(rebuilt, key)
                for key in (
                    "platform",
                    "source_id",
                    "source_url",
                    "title",
                    "source_name",
                    "published_at",
                )
            )
        ):
            raise EvidenceError("poster_input_evidence_changed")
        return media

    def validate_for_publication(self, session, source):
        hashes = sorted(
            image["sha256"] for image in source.raw_payload["poster_evidence"]["images"]
        )
        assets = session.scalars(
            select(PosterAsset)
            .where(PosterAsset.sha256.in_(hashes))
            .order_by(PosterAsset.sha256)
            .with_for_update()
        ).all()
        if len(assets) != len(hashes) or any(asset.deleted_at for asset in assets):
            raise EvidenceError("poster_original_unavailable")

    def messages(self, source):
        messages = super().messages(source)
        messages[0]["content"] += (
            "\n本任务包含分隔的原文正文及海报OCR。图片不是已核实事实。必须比较正文和每张海报的活动身份、日期、时间、地点；"
            "冲突或疑似OCR错误必须uncertain，reason说明冲突，不能任取一方。不能把出版日期推断为活动年份。"
            "仅日期保持activity_date，时刻未知；二维码仅已解码文本，不曾访问，不声称报名页面可用。"
            "每条事实quote必须完整属于同一正文或同一张图片，可包含该图片内相邻多行，不能跨正文/图片或混合二维码。"
            "相同短语多处出现时选带相邻上下文的唯一证据。海报分隔符不是事实。body_quote只是活动上下文，允许覆盖其正文及海报。"
            "同一活动的正文及海报只能建一个活动，不按图片数量重复建活动。"
        )
        data = json.loads(messages[1]["content"])
        data["evidence_origins"] = source.raw_payload["poster_evidence"]["origins"]
        messages[1]["content"] = json.dumps(data, ensure_ascii=False)
        return messages

    async def extract(self, source):
        self.verify(source)
        return await super().extract(source)

    def validate_selection(self, selected, source):
        media = self.verify(source)
        result = validate_split(selected, source)
        body = labeled_facts(media["body"])
        for image in media["images"]:
            text = "\n".join(source.content[line["start"] : line["end"]] for line in image["lines"])
            other = labeled_facts(text)
            if conflicting_facts(body, other):
                result["blocked"] = "poster_body_image_conflict"
        proof = {
            path: locate(
                source,
                quote,
                allow_title=path.endswith((".title.quote", ".target_quote", ".change_quote")),
            )
            for path, quote in quotes(selected.model_dump(mode="json"))
        }
        result["media_evidence"] = proof
        for index, event in enumerate(result["events"]):
            event["media_evidence"] = {
                path: value
                for path, value in proof.items()
                if path.startswith(f".events.{index}.") or path.startswith(".shared_")
            }
        return result


class PosterSplitProcessor(SplitProcessor):
    def normalize(self, source):
        self.model.verify(source)
        return normalize_source(source).model_copy(update={"raw_payload": source.raw_payload})

    def extra_context(self, source):
        return {"poster_evidence": source.raw_payload["poster_evidence"]}
