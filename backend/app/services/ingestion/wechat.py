"""Offline import of public/authorized WeChat text; never bypass an access challenge."""

import argparse
import json
import re
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.schemas.information import InformationInput


def article_identity(value: str) -> tuple[str, str]:
    """Return a stable identity and a link without session/tracking parameters.

    Short and long links cannot be equated without publisher evidence. Keep the
    same link form on subsequent captures; neither title nor publisher is an ID.
    """
    url = urlsplit(value)
    if (
        url.scheme != "https"
        or url.hostname != "mp.weixin.qq.com"
        or url.port not in {None, 443}
        or url.username is not None
        or url.password is not None
    ):
        raise ValueError("use an HTTPS mp.weixin.qq.com article URL")
    short = re.fullmatch(r"/s/([A-Za-z0-9_-]+)", url.path)
    if short:
        return short[1], "https://mp.weixin.qq.com" + url.path
    if url.path != "/s":
        raise ValueError("use a WeChat article link, not a login or verification page")
    pairs = parse_qsl(url.query, keep_blank_values=True)
    keys = ("__biz", "mid", "idx", "sn")
    data = {}
    for key, item in pairs:
        if key in keys:
            if key in data:
                raise ValueError("duplicate article identity parameters")
            data[key] = item
    if (
        not re.fullmatch(r"[A-Za-z0-9+/=_-]{1,128}", data.get("__biz", ""))
        or not re.fullmatch(r"[1-9][0-9]{0,19}", data.get("mid", ""))
        or not re.fullmatch(r"[1-9][0-9]{0,5}", data.get("idx", ""))
        or ("sn" in data and not re.fullmatch(r"[a-fA-F0-9]{32}", data["sn"]))
    ):
        raise ValueError("long links require valid __biz, mid, idx and optional sn")
    identity = f"{data['__biz']}:{data['mid']}:{data['idx']}"
    canonical = urlunsplit(
        (
            "https",
            "mp.weixin.qq.com",
            "/s",
            urlencode([(key, data[key]) for key in keys if key in data]),
            "",
        )
    )
    return identity, canonical


def normalize_snapshot(data: dict) -> InformationInput:
    if not isinstance(data, dict):
        raise ValueError("each snapshot must be an object")
    identity, link = article_identity(str(data.get("source_url", "")))
    if data.get("source_id") is not None and data["source_id"] != identity:
        raise ValueError("source_id does not match the article link")
    item = InformationInput.model_validate({**data, "source_id": identity, "source_url": link})
    if item.platform != "wechat" or not item.title or not item.source_name:
        raise ValueError("snapshot requires wechat platform, article title and publisher")
    return item


class WeChatSnapshotSource:
    platform = "wechat"

    def __init__(self, snapshot: Path) -> None:
        self.snapshot = snapshot

    def fetch(self) -> Iterable[InformationInput]:
        if self.snapshot.stat().st_size > 10_000_000:
            raise ValueError("snapshot exceeds 10 MB")
        data = json.loads(self.snapshot.read_text(encoding="utf-8-sig"))
        rows = data if isinstance(data, list) else [data]
        if not 1 <= len(rows) <= 100:
            raise ValueError("import 1-100 snapshots")
        # Validate the entire input before the caller opens a write transaction.
        items = tuple(normalize_snapshot(row) for row in rows)
        if len({item.source_id for item in items}) != len(items):
            raise ValueError("duplicate article identities in one snapshot batch")
        return items


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument(
        "--output", type=Path, required=True, help="normalized text JSON outside the repository"
    )
    args = parser.parse_args()
    try:
        if args.output.resolve() == args.snapshot.resolve():
            raise ValueError("output must not overwrite source material")
        items = WeChatSnapshotSource(args.snapshot).fetch()
        # Preparation does not publish caller-supplied event guesses. Route the
        # original text through the standard split processor afterwards.
        for item in items:
            fields = item.model_dump()
            if any(fields[key] for key in fields if key.startswith("activity_")) or (
                item.place_id or item.registration_deadline_at
            ):
                raise ValueError("prepare article-only text; process event facts separately")
        args.output.write_text(
            json.dumps(
                [item.model_dump(mode="json") for item in items], ensure_ascii=False, indent=2
            ),
            encoding="utf-8",
        )
        print(json.dumps({"articles": len(items), "published": False}))
    except (ValueError, OSError) as exc:
        parser.exit(1, f"WeChat snapshot preparation failed: {exc}\n")


if __name__ == "__main__":
    main()
