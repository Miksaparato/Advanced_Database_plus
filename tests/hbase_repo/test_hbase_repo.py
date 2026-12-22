"""成员A · HbaseRepository 单元测试（用 InMemoryClient，无需 HBase 集群）。

覆盖：RowKey 契约锁定、list_comments 扁平化/类型转换/缺省推导、16 路 salt scan、
聚合 JSON 解析、复核队列过滤、update_comment_ai、replace_pain_index、save_aggregate。
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from stone_core import rowkeys

from backend.app.repositories.hbase_client import InMemoryClient
from backend.app.repositories.hbase_repo import HbaseRepository

ROOT = Path(__file__).resolve().parents[2]

TABLE_COMMENT = "ns_stone:t_comment"
TABLE_AGG = "ns_stone:t_agg"
TABLE_REVIEW = "ns_stone:t_review_queue"
TABLE_PAIN = "ns_stone:t_pain_index"


@pytest.fixture()
def repo(tmp_path):
    settings = SimpleNamespace(
        config_dir=ROOT / "config",
        state_file_path=tmp_path / "admin_state.json",
        project_root=ROOT,
    )
    return HbaseRepository(settings, client=InMemoryClient())


# ------------------------------------------------------------------ RowKey 契约
def test_rowkey_handoff_vectors():
    assert rowkeys.salt_hex("BV1P10DEMO01", "7300000000000001") == "0d"
    assert rowkeys.salt_hex("BV1P10DEMO01", "882026010500") == "00"
    assert rowkeys.comment_rowkey("BV1P10DEMO01", "20260105", "7300000000000001") == \
        "0d|BV1P10DEMO01|20260105|7300000000000001"
    assert rowkeys.danmaku_rowkey("BV1P10DEMO01", 12, "882026010500") == \
        "00|BV1P10DEMO01|0000000012|882026010500"
    assert rowkeys.pain_index_rowkey("NOISE", "BV1P10DEMO01", "20260105", "7300000000000001") == \
        "NOISE|0d|BV1P10DEMO01|20260105|7300000000000001"


# ------------------------------------------------------------------ comments
def _put_comment(client, bv, batch, rpid, cells):
    client.put(TABLE_COMMENT, rowkeys.comment_rowkey(bv, batch, rpid), cells)


def test_list_comments_flatten_and_defaults(repo):
    bv, batch, rpid = "BV1P10DEMO01", "20260105", "7300000000000001"
    _put_comment(repo._client, bv, batch, rpid, {
        "b:content": "基站漏水", "b:like": "128", "b:mid_hash": "aabb",
        "b:location": "浙江", "b:reply_type": "main", "b:ctime": "1700000000",
        "b:is_up_reply": "false", "b:rcount": "3",
        "a:pain_codes": "BASESTATION_LEAK,AFTERSALE_DISPUTE",
        "a:sentiment": "neg", "a:conf": "0.900", "a:shill_score": "0.010",
        "a:is_ad": "false", "a:risk": "0.800", "a:review_reasons": "low_conf",
        "a:label_version": "rules-v1.1", "a:evidence": "[]",
    })
    rows = repo.list_comments(bv, batch)
    assert len(rows) == 1
    c = rows[0]
    assert c["bv"] == bv and c["batch"] == batch and c["rpid"] == rpid
    assert c["content"] == "基站漏水"
    assert c["like"] == 128 and c["ctime"] == 1700000000 and c["rcount"] == 3
    assert c["is_up_reply"] is False
    assert c["pain_codes"] == ["BASESTATION_LEAK", "AFTERSALE_DISPUTE"]
    assert c["conf"] == pytest.approx(0.9)
    assert c["shill_score"] == pytest.approx(0.01)
    assert c["shill_flag"] is False and c["shill_suspect"] is False
    assert c["invalid"] is False and c["weight"] == 1.0
    assert c["review_reasons"] == ["low_conf"]


def test_list_comments_missing_cf_a_uses_safe_defaults(repo):
    bv, batch, rpid = "BV1P10DEMO01", "20260105", "7300000000000002"
    _put_comment(repo._client, bv, batch, rpid, {
        "b:content": "x", "b:reply_type": "main",
    })
    c = repo.list_comments(bv, batch)[0]
    assert c["sentiment"] == "neutral"
    assert c["conf"] == 0.0
    assert c["pain_codes"] == []
    assert c["evidence"] == "[]"
    assert c["is_ad"] is False
    assert c["shill_score"] == 0.0
    assert c["weight"] == 1.0 and c["invalid"] is False
    assert c["review_reasons"] == []


def test_list_comments_16_way_salt_scan(repo):
    bv, batch = "BV1P10DEMO01", "20260105"
    # 覆盖多个 salt 的 rpid，验证 16 路 scan 归并且按 rowkey 排序
    rpids = ["7300000000000001", "7300000000000002", "7300000000000003"]
    for rpid in rpids:
        _put_comment(repo._client, bv, batch, rpid, {"b:content": "c", "b:reply_type": "main"})
    rows = repo.list_comments(bv, batch)
    assert [r["rpid"] for r in rows] == sorted(rpids)


def test_update_comment_ai_roundtrip(repo):
    bv, batch, rpid = "BV1P10DEMO01", "20260105", "7300000000000001"
    _put_comment(repo._client, bv, batch, rpid, {"b:content": "旧", "b:reply_type": "main"})
    updated = repo.update_comment_ai(bv, batch, rpid, {
        "pain_codes": ["QUALITY_FAULT"], "sentiment": "neg", "conf": 1.0,
        "evidence": "[{\"code\":\"QUALITY_FAULT\",\"start\":0,\"end\":1}]",
        "review_reasons": [], "label_version": "manual-v1", "risk": 0.6,
    })
    assert updated is not None
    assert updated["pain_codes"] == ["QUALITY_FAULT"]
    assert updated["label_version"] == "manual-v1"
    assert repo.update_comment_ai(bv, batch, "999", {"conf": 1.0}) is None


# ------------------------------------------------------------------ pain index
def test_replace_pain_index_for_comment(repo):
    bv, batch, rpid = "BV1P10DEMO01", "20260105", "7300000000000001"
    repo._client.put(TABLE_PAIN, rowkeys.pain_index_rowkey("NOISE", bv, batch, rpid),
                     {"i:excerpt": "旧", "i:conf": "0.5", "i:score": "1.0"})
    repo.replace_pain_index_for_comment(bv, batch, rpid, [
        {"pain_code": "QUALITY_FAULT", "bv": bv, "batch": batch, "rpid": rpid,
         "excerpt": "新", "conf": 1.0, "score": 0.2},
    ])
    noise = repo.list_pain_index("NOISE", bv, batch)
    quality = repo.list_pain_index("QUALITY_FAULT", bv, batch)
    assert noise == []
    assert len(quality) == 1 and quality[0]["excerpt"] == "新"
    assert quality[0]["score"] == pytest.approx(0.2)


# ------------------------------------------------------------------ aggregates
def test_aggregate_roundtrip(repo):
    bv, batch = "BV1P10DEMO01", "20260105"
    repo.save_aggregate({
        "bv": bv, "batch": batch, "risk_score": 45, "risk_level": "中危",
        "credibility": 0.72, "conclusion": "结论", "top_defects": [{"pain_code": "NOISE"}],
        "factors": {"valid_n": 10, "total": 20}, "trend": {"NOISE": {"prev": 1, "curr": 2}},
        "publish_status": "published", "reviewer": "组长", "published_at": "2026-12-22T10:00:00+08:00",
        "computed_at": "2026-12-22T09:00:00+08:00", "model_version": "risk-v1.1",
    })
    agg = repo.get_aggregate(bv, batch)
    assert agg["risk_score"] == 45 and agg["risk_level"] == "中危"
    assert agg["credibility"] == pytest.approx(0.72)
    assert agg["top_defects"] == [{"pain_code": "NOISE"}]
    assert agg["factors"] == {"valid_n": 10, "total": 20}
    assert agg["trend"]["NOISE"]["curr"] == 2
    assert agg["publish_status"] == "published"


# ------------------------------------------------------------------ review queue
def test_review_queue_filters_and_parses(repo):
    repo._client.put(TABLE_REVIEW, "20260105|7300000000000001", {
        "q:content": "领券", "q:labels": '{"pain_codes":[],"is_ad":true}',
        "q:conf": "0.6", "q:status": "pending", "q:reviewer": "", "q:bv": "BV1P10DEMO01",
        "q:reasons": "ad_review,low_conf",
    })
    repo._client.put(TABLE_REVIEW, "20260105|7300000000000002", {
        "q:content": "x", "q:labels": "{}", "q:conf": "0.9",
        "q:status": "accepted", "q:bv": "BV1P10DEMO01", "q:reasons": "",
    })
    pending = repo.list_review_queue(batch="20260105", status="pending")
    assert len(pending) == 1 and pending[0]["rpid"] == "7300000000000001"
    assert pending[0]["labels"] == {"pain_codes": [], "is_ad": True}
    assert pending[0]["reasons"] == ["ad_review", "low_conf"]
    assert pending[0]["conf"] == pytest.approx(0.6)


def test_save_review_item(repo):
    repo.save_review_item({
        "batch": "20260105", "rpid": "1", "bv": "BV1P10DEMO01", "content": "c",
        "labels": {"pain_codes": ["NOISE"]}, "conf": 0.8, "status": "modified",
        "reviewer": "组长", "reasons": ["low_conf"], "resolution": {"action": "override"},
    })
    items = repo.list_review_queue(batch="20260105", status="modified")
    assert len(items) == 1
    assert items[0]["labels"]["pain_codes"] == ["NOISE"]
    assert items[0]["resolution"] == {"action": "override"}


# ------------------------------------------------------------------ health / videos
def test_health_ok_with_inmemory(repo):
    assert repo.health()["ok"] is True


def test_videos_empty(repo):
    assert repo.list_videos() == []
    assert repo.get_video("BV1P10DEMO01") is None
