"""Explicit, bounded collection from three PKU publishers; no API-startup crawling."""

import argparse
import hashlib
import json
import re
import time
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app.db.session import Database
from app.schemas.information import InformationInput
from app.services.content.aggregation import InformationAggregator
from app.services.content.catalog import register_places
from app.services.content.locations import LocationResolver

SOURCES = {
    "library": ("lib.pku.edu.cn", "北京大学图书馆"),
    "hall": ("hall.pku.edu.cn", "北京大学百周年纪念讲堂"),
    "math": ("math.pku.edu.cn", "北京大学数学科学学院"),
}
MANIFEST = Path(__file__).with_name("official_events.json")
VERSION = "pku-official-v2"
ARTICLE_CLASSES = {
    "library": {"info_box", "article"},
    "math": {"capusList"},
    "hall": {"infoBox", "tabListBox"},
}


class ArticleHTML(HTMLParser):
    def __init__(self, classes: set[str] | None = None):
        super().__init__()
        self.parts = []
        self.meta = {}
        self.skip = 0
        self.classes = classes
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "div" and self.classes is not None:
            if self.depth:
                self.depth += 1
            elif self.classes.intersection(attrs.get("class", "").split()):
                self.depth = 1
        if tag in {"script", "style"}:
            self.skip += 1
        if tag == "meta":
            self.meta[attrs.get("name", "")] = attrs.get("content", "")
        if self.active and tag in {"p", "div", "br", "h2", "li"}:
            self.parts.append("\n")

    @property
    def active(self):
        return self.classes is None or self.depth > 0

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.skip = max(0, self.skip - 1)
        if self.active and tag in {"p", "div", "h2", "li"}:
            self.parts.append("\n")
        if tag == "div" and self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if self.active and not self.skip:
            self.parts.append(data)

    @property
    def text(self):
        return "\n".join(" ".join(x.split()) for x in "".join(self.parts).splitlines() if x.strip())


def required(pattern, text):
    match = re.search(pattern, text)
    if match is None:
        raise ValueError(f"Source layout changed / missing evidence: {pattern}")
    return match


def parse_article(source: str, url: str, html: str, fetched_at: datetime) -> InformationInput:
    host, name = SOURCES[source]
    if urlsplit(url).scheme != "https" or urlsplit(url).hostname != host:
        raise ValueError("URL is not an allowed direct publisher")
    document = ArticleHTML()
    document.feed(html)
    text = document.text
    title = document.meta.get("ArticleTitle", "").strip()
    if not title or title == "null":
        raise ValueError("Missing article title; possible verification page")
    end = None
    if source == "library":
        evidence = required(
            r"时\s*间：\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s*至\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2})",
            text,
        )
        start, end = (datetime.fromisoformat(v + "+08:00") for v in evidence.groups())
        # Prefer the complete address in the body, rather than a context-free room name.
        # Prefer the full body address; otherwise accept the spaced metadata label.
        full_address = re.search(r"地点：\s*([^\n]*图书馆[^\n]*)", text)
        location = (
            full_address.group(1)
            if full_address
            else required(r"地\s*点：\s*([^\n]*图书馆[^\n]*)", text).group(1)
        )
    elif source == "math":
        evidence = required(
            r"时间：\s*(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2})\s*-\s*(\d{2}:\d{2})", text
        )
        date, begin, finish = evidence.groups()
        start = datetime.fromisoformat(f"{date}T{begin}+08:00")
        end = datetime.fromisoformat(f"{date}T{finish}+08:00")
        location = required(r"地点：\s*([^\n]+)", text).group(1)
    else:
        evidence = required(
            r"时间：\s*(\d{4})年(\d{1,2})月(\d{1,2})日[^\n\d]*(\d{1,2}):(\d{2})", text
        )
        year, month, day, hour, minute = map(int, evidence.groups())
        start = datetime.fromisoformat(f"{year:04}-{month:02}-{day:02}T{hour:02}:{minute:02}+08:00")
        location = required(r"地点：\s*([^\n]+)", text).group(1)
    # Capture publisher article containers, excluding navigation/footer text. Keep
    # the fact excerpt for older layouts without these containers; never pretend
    # images/QR codes were read. Complete HTML stays in the collection snapshots.
    body = ArticleHTML(ARTICLE_CLASSES[source])
    body.feed(html)
    content = f"{title}\n{evidence.group(0)}\n地点：{location}"
    if body.text:
        content += "\n\n" + body.text
    return InformationInput(
        platform=f"pku_{source}",
        source_id=Path(urlsplit(url).path).stem + ":event:1",
        source_url=url,
        source_name=name,
        title=title,
        content=content,
        fetched_at=fetched_at,
        activity_location=location,
        activity_start_at=start,
        activity_end_at=end,
        activity_date=start.date(),
        raw_payload={
            "article_url": url,
            "event_key": "1",
            "parser_version": VERSION,
            "text_scope": "article_containers" if body.text else "event_excerpt",
            "html_sha256": hashlib.sha256(html.encode()).hexdigest(),
            "time_evidence": evidence.group(0),
            "location_evidence": location,
            "review_status": "parsed",
            "timezone": "Asia/Shanghai",
        },
    )


def parse_source_article(
    source: str, url: str, html: str, fetched_at: datetime
) -> InformationInput:
    """Article-only input: do not require or preselect the first event's fields."""
    host, name = SOURCES[source]
    if urlsplit(url).scheme != "https" or urlsplit(url).hostname != host:
        raise ValueError("URL is not an allowed direct publisher")
    document = ArticleHTML()
    document.feed(html)
    title = document.meta.get("ArticleTitle", "").strip()
    body = ArticleHTML(ARTICLE_CLASSES[source])
    body.feed(html)
    if not title or title == "null" or not body.text:
        raise ValueError("Missing article title/container; cannot claim complete source text")
    return InformationInput(
        platform=f"pku_{source}",
        source_id=Path(urlsplit(url).path).stem,
        source_url=url,
        source_name=name,
        title=title,
        content=body.text,
        fetched_at=fetched_at,
        raw_payload={
            "parser_version": "pku-source-article-v1",
            "text_scope": "article_containers",
            "html_sha256": hashlib.sha256(html.encode()).hexdigest(),
        },
    )


def collect(manifest: Path, output: Path, *, for_agent=False) -> list[InformationInput]:
    entries = json.loads(manifest.read_text(encoding="utf-8"))
    if not 1 <= len(entries) <= 20:
        raise ValueError("Choose 1–20 article URLs per batch")
    output.mkdir(parents=True, exist_ok=True)
    records, failures = [], []
    with httpx.Client(timeout=20, follow_redirects=False) as client:
        for entry in entries:
            source, url = entry["source"], entry["url"]
            if urlsplit(url).hostname != SOURCES[source][0] or urlsplit(url).scheme != "https":
                raise ValueError("Only configured publisher URLs are accepted")
            try:
                for attempt in range(3):
                    try:
                        response = client.get(url)
                        response.raise_for_status()
                        break
                    except (httpx.TransportError, httpx.HTTPStatusError):
                        if attempt == 2:
                            raise
                        time.sleep(attempt + 1)
                html = response.content.decode("utf-8")
                fetched = datetime.now(UTC)
                digest = hashlib.sha256(html.encode()).hexdigest()
                (output / f"{digest}.html").write_text(html, encoding="utf-8")
                parse = parse_source_article if for_agent else parse_article
                record = parse(source, url, html, fetched)
                records.append(record)
                print(f"Collected {source}: {record.title}")
            except (ValueError, httpx.HTTPError) as exc:
                failures.append({"url": url, "error": str(exc)})
            time.sleep(0.3)
    (output / "records.json").write_text(
        json.dumps([r.model_dump(mode="json") for r in records], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (output / "failures.json").write_text(
        json.dumps(failures, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if failures:
        raise ValueError(
            f"{len(failures)} articles require review; no database import. See {output}"
        )
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--output", type=Path, default=Path(".local/official-events"))
    parser.add_argument(
        "--import-records", type=Path, help="Replay previously collected records without network"
    )
    parser.add_argument("--write", action="store_true", help="Explicitly import into DATABASE_URL")
    parser.add_argument(
        "--agent", action="store_true", help="Use automatic Agent splitting with --write"
    )
    args = parser.parse_args()
    if args.agent and not args.write:
        parser.error("--agent requires --write")
    records = (
        [InformationInput.model_validate(r) for r in json.loads(args.import_records.read_text())]
        if args.import_records
        else collect(args.manifest, args.output, for_agent=args.agent)
    )
    if args.write:
        database = Database.from_environment()
        if database.session_factory is None:
            raise RuntimeError("Set a migrated development DATABASE_URL first")
        try:
            if args.agent:
                import asyncio

                from app.services.content.splitting.service import SplitProcessor

                with database.session_factory.begin() as session:
                    register_places(session)
                service = SplitProcessor(database.session_factory)

                async def process_articles():
                    return [await service.process(service.submit(row)) for row in records]

                results = asyncio.run(process_articles())
                print(
                    json.dumps(
                        [
                            {
                                "job_id": str(row["id"]),
                                "status": row["status"],
                                "result": row["review"],
                            }
                            for row in results
                        ],
                        ensure_ascii=True,
                    )
                )
                if any(row["status"] != "published" for row in results):
                    raise SystemExit(1)
                return
            with database.session_factory.begin() as session:
                register_places(session)
                resolver = LocationResolver(session)
                unresolved = [
                    r.source_id
                    for r in records
                    if resolver.resolve(r.activity_location).status != "matched"
                ]
                if unresolved:
                    raise ValueError(f"Review unresolved places before importing: {unresolved}")
            with database.session_factory() as session:
                result = InformationAggregator(session).ingest(records)
            print(
                f"Imported {len(result)} events from {len({r.platform for r in result})} publishers"
            )
        finally:
            database.close()


if __name__ == "__main__":
    main()
