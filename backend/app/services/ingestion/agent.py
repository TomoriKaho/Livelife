"""Explicit ingestion → #101 Agent processing → atomically published activities."""

from app.schemas.information import InformationInput


async def collect_with_agent(source, processor):
    rows = []
    for row in source.fetch():
        if len(rows) >= 100:
            raise ValueError("Agent ingestion accepts at most 100 articles per batch")
        rows.append(row)
    articles = [InformationInput.model_validate(row) for row in rows]
    if any(row.platform != source.platform for row in articles):
        raise ValueError("source platform mismatch")
    return [await processor.process(processor.submit(row)) for row in articles]
