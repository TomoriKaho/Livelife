from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import InformationRecord, SourceArticle
from app.repositories.sql.information import InformationRepository
from app.schemas.information import Information, InformationInput
from app.services.content.changes import protect_confirmed_fields
from app.services.content.locations import LocationResolver

MAX_BATCH_SIZE = 1000


class InformationAggregator:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.repository = InformationRepository(session)

    def ingest(self, records: Iterable[InformationInput]) -> tuple[Information, ...]:
        """Validate a bounded batch, then persist it atomically in a fresh Session."""
        batch: list[InformationInput] = []
        for record in records:
            if len(batch) >= MAX_BATCH_SIZE:
                raise ValueError(f"a batch may contain at most {MAX_BATCH_SIZE} records")
            batch.append(InformationInput.model_validate(record))
        if not batch:
            return ()

        processed_at = datetime.now(UTC)
        with self.session.begin():
            resolver = LocationResolver(self.session)
            for item in batch:
                canonical_id = item.source_id
                if item.platform.startswith("pku_") and canonical_id.endswith(":event:1"):
                    canonical_id = canonical_id[:-8]
                managed = self.session.scalar(
                    select(SourceArticle.id).where(
                        SourceArticle.platform == item.platform,
                        SourceArticle.source_id == canonical_id,
                    )
                )
                projection = self.session.scalar(
                    select(InformationRecord)
                    .where(
                        InformationRecord.platform == item.platform,
                        InformationRecord.source_id == item.source_id,
                    )
                    .with_for_update(of=InformationRecord)
                )
                if managed is not None or (
                    projection is not None and projection.record_kind == "activity"
                ):
                    raise ValueError(
                        "managed articles/activities must use the Agent split workflow"
                    )
                resolution = resolver.resolve(item.activity_location, item.place_id)
                if projection is not None and projection.activity_revision:
                    if item.fetched_at > projection.fetched_at:
                        values = item.model_dump(exclude={"source_url", "raw_payload"})
                        values.update(
                            source_url=str(item.source_url) if item.source_url else None,
                            content=item.content.strip(),
                            raw_content=item.content,
                            raw_payload=item.raw_payload,
                            processed_at=processed_at,
                        )
                        for key, value in protect_confirmed_fields(projection, values).items():
                            setattr(projection, key, value)
                else:
                    self.repository.upsert(item, processed_at, resolution)
            self.session.flush()
            # Multiple observations of a source within a batch return its final snapshot once.
            identities = dict.fromkeys((item.platform, item.source_id) for item in batch)
            result = tuple(
                Information.model_validate(self.repository.get_by_source(platform, source_id))
                for platform, source_id in identities
            )
        return result
