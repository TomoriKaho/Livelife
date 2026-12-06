"""Originals are private files; SQL holds provenance, permission and deletion audit."""

import hashlib
import io
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.db.models import PosterAsset, PosterSource
from app.services.content.posters.contracts import PosterLimits, media_root
from app.services.content.processing.service import digest
from app.services.ingestion.poster_images import ImageError, allowed_url, download_image


class ImageStore:
    def __init__(self, sessions, *, root=None, limits=None, hosts=()):
        self.sessions = sessions
        self.root = Path(root or media_root()).resolve()
        self.limits = limits or PosterLimits.environment()
        self.hosts = frozenset(hosts)

    def path(self, sha):
        if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            raise ImageError("invalid_image_hash")
        directory = self.root / "images"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / sha
        if path.resolve().parent != directory.resolve() or directory.resolve().parent != self.root:
            raise ImageError("image_path_outside_store")
        return path

    def read(self, sha):
        with self.sessions() as session:
            asset = session.get(PosterAsset, sha)
            if not asset or asset.deleted_at:
                raise ImageError("image_not_available")
            if (
                asset.size > self.limits.max_bytes
                or asset.width * asset.height > self.limits.max_pixels
                or max(asset.width, asset.height) > 8000
            ):
                raise ImageError("stored_image_exceeds_current_limits")
        try:
            with self.path(sha).open("rb") as file:
                data = file.read(self.limits.max_bytes + 1)
        except OSError as error:
            raise ImageError("image_original_missing") from error
        if len(data) > self.limits.max_bytes or hashlib.sha256(data).hexdigest() != sha:
            raise ImageError("image_original_changed")
        return data

    def inspect(self, data):
        if len(data) > self.limits.max_bytes:
            raise ImageError("image_too_large")
        try:
            from PIL import Image

            with Image.open(io.BytesIO(data)) as image:
                width, height = image.size
                if (
                    image.format not in {"PNG", "JPEG", "WEBP"}
                    or getattr(image, "n_frames", 1) != 1
                ):
                    raise ImageError("unsupported_image_format")
                if (
                    min(width, height) < 64
                    or max(width, height) > 8000
                    or width * height > self.limits.max_pixels
                ):
                    raise ImageError("image_dimensions_out_of_bounds")
                image.verify()
                format_name = image.format
            with Image.open(io.BytesIO(data)) as decoded:
                # EXIF rotation would change coordinates relative to the original.
                if decoded.getexif().get(274, 1) != 1:
                    raise ImageError("image_orientation_requires_normalization")
                decoded.load()
            return {"width": width, "height": height, "format": format_name, "size": len(data)}
        except ImportError as error:
            raise ImageError("install_posters_dependency_group") from error
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
            if isinstance(error, ImageError):
                raise
            raise ImageError("invalid_image") from error

    async def acquire(self, image, article, *, refresh=False):
        url = str(image.url) if image.url else None
        sha = None
        if url:
            allowed_url(url, self.hosts)
            if not refresh:
                with self.sessions() as session:
                    sha = session.scalar(
                        select(PosterSource.asset_sha256)
                        .where(PosterSource.image_url == url)
                        .order_by(PosterSource.fetched_at.desc(), PosterSource.key)
                        .limit(1)
                    )
            data = (
                self.read(sha)
                if sha
                else await download_image(url, hosts=self.hosts, max_bytes=self.limits.max_bytes)
            )
        else:
            try:
                with Path(image.path).open("rb") as file:
                    data = file.read(self.limits.max_bytes + 1)
            except OSError as error:
                raise ImageError("image_file_unavailable") from error
        metadata = self.inspect(data)
        sha = hashlib.sha256(data).hexdigest()
        path = self.path(sha)
        source = article.model_dump(mode="json")
        # Replays do not create a new observation solely because the fetch time changed.
        stable = {k: v for k, v in source.items() if k != "fetched_at"}
        key = digest([sha, url, stable, image.authorization.strip()])
        now = datetime.now(UTC)
        with self.sessions.begin() as session:
            session.execute(
                update(PosterAsset).where(PosterAsset.sha256 == sha).values(size=PosterAsset.size)
            )
            asset = session.get(PosterAsset, sha)
            if asset and asset.deleted_at:
                raise ImageError("image_explicitly_deleted")
            if asset is None:
                session.add(PosterAsset(sha256=sha, created_at=now, **metadata))
                try:
                    session.flush()
                except IntegrityError as error:
                    raise ImageError("concurrent_import_retry") from error
            if not path.exists():
                temporary = path.with_suffix("." + uuid4().hex)
                try:
                    temporary.write_bytes(data)
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
            if session.get(PosterSource, key) is None:
                session.add(
                    PosterSource(
                        key=key,
                        asset_sha256=sha,
                        source=source,
                        image_url=url,
                        authorization=image.authorization.strip(),
                        fetched_at=now,
                    )
                )
        return {"observation": key, "sha256": sha, **metadata}

    def delete(self, sha, *, reason):
        if not reason.strip() or len(reason) > 1000:
            raise ImageError("deletion_reason_required")
        with self.sessions.begin() as session:
            asset = session.scalar(
                select(PosterAsset).where(PosterAsset.sha256 == sha).with_for_update()
            )
            if asset is None:
                raise ImageError("image_not_found")
            asset.deleted_at, asset.deletion_reason = datetime.now(UTC), reason.strip()
        # Metadata and past evidence stay available for audit; new processing is blocked.
        self.path(sha).unlink(missing_ok=True)
