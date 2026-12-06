"""Bounded input and OCR evidence; pixel coordinates refer to the stored, unrotated original."""

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    HttpUrl,
    model_validator,
)

from app.core.config import _int_env
from app.schemas.information import Platform, ShortText, SourceId


@dataclass(frozen=True)
class PosterLimits:
    max_bytes: int = 8_000_000
    max_pixels: int = 16_000_000
    daily_images: int = 100
    timeout: int = 90
    min_confidence: float = 0.90

    @classmethod
    def environment(cls):
        return cls(
            **{
                key: _int_env(name, default, minimum=1)
                for key, name, default in (
                    ("max_bytes", "POSTER_MAX_BYTES", 8_000_000),
                    ("max_pixels", "POSTER_MAX_PIXELS", 16_000_000),
                    ("daily_images", "POSTER_DAILY_IMAGES", 100),
                    ("timeout", "POSTER_TIMEOUT_SECONDS", 90),
                )
            }
        )


def media_root():
    return Path(os.getenv("POSTER_STORAGE_DIR", ".local/posters")).expanduser().resolve()


class Article(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform: Platform
    source_id: SourceId
    source_url: HttpUrl
    title: ShortText
    source_name: ShortText | None = None
    content: str = Field(default="", max_length=40000)
    fetched_at: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))
    published_at: AwareDatetime | None = None


class ImageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str | None = Field(default=None, max_length=4096)
    url: HttpUrl | None = None
    authorization: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def one_input(self):
        if bool(self.path) == bool(self.url) or not self.authorization.strip():
            raise ValueError("provide one path or url and explicit processing authorization")
        return self


class Packet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    article: Article
    images: list[ImageInput] = Field(min_length=1, max_length=4)


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal["poster-manifest-v1"] = Field(alias="schema")
    observations: list[Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]] = Field(
        min_length=1, max_length=4
    )
    recognition_jobs: list[UUID] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def matching_entries(self):
        if len(self.observations) != len(self.recognition_jobs):
            raise ValueError("invalid_poster_manifest")
        return self


class Line(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)
    confidence: FiniteFloat = Field(ge=0, le=1)
    box: list[list[FiniteFloat]] = Field(min_length=4, max_length=4)


class QR(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payload: str | None = Field(default=None, max_length=4096)
    box: list[list[FiniteFloat]] = Field(min_length=4, max_length=4)
    kind: Literal["url", "text", "unresolved"]


class Recognition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lines: list[Line] = Field(max_length=400)
    qr_codes: list[QR] = Field(max_length=20)
    elapsed_seconds: FiniteFloat = Field(ge=0)

    def checked(self, width, height, limits):
        for item in [*self.lines, *self.qr_codes]:
            if any(
                len(p) != 2 or not (0 <= p[0] <= width and 0 <= p[1] <= height) for p in item.box
            ):
                raise ValueError("invalid_image_coordinates")
            area = (
                abs(
                    sum(
                        item.box[i][0] * item.box[(i + 1) % 4][1]
                        - item.box[(i + 1) % 4][0] * item.box[i][1]
                        for i in range(4)
                    )
                )
                / 2
            )
            if area < 1:
                raise ValueError("degenerate_image_coordinates")
        if any(not line.text.strip() for line in self.lines):
            raise ValueError("empty_recognition_line")
        reasons = []
        for qr in self.qr_codes:
            if qr.kind == "url":
                parsed = urlsplit(qr.payload or "")
                if (
                    parsed.scheme not in {"http", "https"}
                    or not parsed.hostname
                    or parsed.username
                    or parsed.password
                    or any(ord(c) < 32 for c in (qr.payload or ""))
                ):
                    raise ValueError("invalid_qr_url")
            elif qr.kind == "unresolved" and qr.payload:
                raise ValueError("invalid_unresolved_qr")
        if not self.lines or sum(len(line.text) for line in self.lines) < 10:
            reasons.append("insufficient_text")
        if any(line.confidence < limits.min_confidence for line in self.lines):
            reasons.append("low_ocr_confidence")
        if any(q.kind == "unresolved" or not q.payload for q in self.qr_codes):
            reasons.append("unresolved_qr")
        if (
            any(word in "".join(line.text for line in self.lines) for word in ("扫码", "二维码"))
            and not self.qr_codes
        ):
            reasons.append("mentioned_qr_not_detected")
        return reasons
