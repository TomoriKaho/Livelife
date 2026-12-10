"""Synthetic fixtures only; no captured publisher text or session credentials."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.services.ingestion.wechat import (
    WeChatSnapshotSource,
    article_identity,
    normalize_snapshot,
)

LONG = "https://mp.weixin.qq.com/s?__biz=TXlBY2NvdW50&mid=123&idx=1"


def snapshot(**changes):
    return {
        "platform": "wechat",
        "source_url": LONG,
        "source_name": "合成测试号",
        "title": "合成测试文章",
        "content": "公开文章原文，活动时间和地点均未公布。",
        "fetched_at": "2026-12-06T12:00:00Z",
        **changes,
    }


def test_long_identity_ignores_tracking_order_fragment_and_signature():
    first = normalize_snapshot(snapshot())
    second = normalize_snapshot(
        snapshot(
            source_url=(
                "https://mp.weixin.qq.com/s?idx=1&mid=123&__biz=TXlBY2NvdW50"
                "&scene=1&pass_ticket=do-not-store&sn=" + "a" * 32 + "#rd"
            )
        )
    )
    assert first.source_id == second.source_id == "TXlBY2NvdW50:123:1"
    assert "pass_ticket" not in str(second.source_url)
    assert first.activity_date is None and first.activity_location is None
    assert first.published_at is None
    assert normalize_snapshot(snapshot(source_url=LONG.replace("idx=1", "idx=2"))).source_id != (
        first.source_id
    )


def test_short_identity_remains_backward_compatible():
    assert article_identity("https://mp.weixin.qq.com/s/known-id?scene=2#rd") == (
        "known-id",
        "https://mp.weixin.qq.com/s/known-id",
    )
    assert (
        normalize_snapshot(
            snapshot(source_url="https://mp.weixin.qq.com/s/known-id", source_id="known-id")
        ).source_id
        == "known-id"
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://mp.weixin.qq.com/s/abc",
        "https://example.com/s/abc",
        "https://mp.weixin.qq.com.evil.test/s/abc",
        "https://user:secret@mp.weixin.qq.com/s/abc",
        "https://mp.weixin.qq.com:444/s/abc",
        "https://mp.weixin.qq.com/mp/verify",
        "https://mp.weixin.qq.com/s?mid=123",
        LONG + "&mid=456",
        LONG + "&sn=bad",
        LONG.replace("idx=1", "idx=0"),
    ],
)
def test_invalid_links_rejected(url):
    with pytest.raises(ValueError):
        normalize_snapshot(snapshot(source_url=url))


@pytest.mark.parametrize(
    "changes",
    [
        {"source_id": "incorrect"},
        {"source_id": []},
        {"platform": "manual"},
        {"title": None},
        {"source_name": None},
        {"content": "  "},
    ],
)
def test_missing_or_conflicting_metadata_rejected(changes):
    with pytest.raises(ValueError):
        normalize_snapshot(snapshot(**changes))


def test_batch_validates_before_yield_and_rejects_duplicate_identity(tmp_path):
    file = tmp_path / "input.json"
    file.write_text(
        json.dumps([snapshot(), snapshot(source_url=LONG + "&scene=2")]), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="duplicate"):
        WeChatSnapshotSource(file).fetch()
    file.write_text(json.dumps([snapshot(), snapshot(content="")]), encoding="utf-8")
    with pytest.raises(ValueError):
        WeChatSnapshotSource(file).fetch()
    file.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError):
        WeChatSnapshotSource(file).fetch()


def test_prepare_cli_writes_article_only_and_never_changes_input(tmp_path):
    source, output = tmp_path / "input.json", tmp_path / "output.json"
    source.write_text(json.dumps(snapshot(), ensure_ascii=False), encoding="utf-8")
    before = source.read_bytes()
    command = [
        sys.executable,
        "-m",
        "app.services.ingestion.wechat",
        str(source),
        "--output",
        str(output),
    ]
    result = subprocess.run(command, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"articles": 1, "published": False}
    assert source.read_bytes() == before
    prepared = json.loads(output.read_text(encoding="utf-8"))[0]
    assert prepared["source_id"] == article_identity(LONG)[0]
    assert prepared["content"] == snapshot()["content"]
    source.write_text(json.dumps(snapshot(activity_date="2026-12-06")), encoding="utf-8")
    output.unlink()
    result = subprocess.run(command, capture_output=True)
    assert result.returncode != 0
    assert not output.exists()


@pytest.mark.parametrize(
    "capture_url, metadata",
    [
        (LONG + "&scene=3#rd", {}),
        (
            "https://mp.weixin.qq.com/s/synthetic-short",
            {"biz": "TXlBY2NvdW50", "mid": "123", "idx": "1"},
        ),
    ],
)
def test_browser_capture_long_link_matches_python_identity(capture_url, metadata):
    # No network, browser, source material or model. Exercise the actual capture JS.
    script = Path("app/services/ingestion/wechat_capture.js").read_text(encoding="utf-8")
    harness = """
const capture = eval('(' + process.argv[1] + ')');
const values = {'#activity-name':'合成文章','#js_name':'合成号',
                '#js_content':'合成正文','#publish_time':'2026年12月6日 20:00'};
global.window = JSON.parse(process.argv[3]);
global.document = {querySelector: key => ({innerText: values[key]})};
capture({url:()=>process.argv[2],evaluate:fn=>fn()}).then(x=>console.log(JSON.stringify(x)));
"""
    result = subprocess.run(
        ["node", "-e", harness, script, capture_url, json.dumps(metadata)],
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    item = normalize_snapshot(json.loads(result.stdout))
    assert item.content == "合成正文"
    assert item.source_id == article_identity(LONG)[0]
    assert str(item.source_url) == LONG
