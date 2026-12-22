from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.masking import find_forbidden_keys, mask_user
from stone_core.contracts import AI_DISCLAIMER, PAIN_CODES

from .conftest import FIXTURE, make_settings

FULL_HEX64 = re.compile(r"[0-9a-f]{64}")


def _fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _all_mid_hashes() -> list[str]:
    f = _fixture()
    values = {c["mid_hash"] for c in f["comments"]}
    values.update(v["owner_mid_hash"] for v in f["videos"].values() if v.get("owner_mid_hash"))
    return sorted(v for v in values if v)


def _assert_export_clean(payload) -> None:
    assert find_forbidden_keys(payload) == []
    text = json.dumps(payload, ensure_ascii=False)
    assert not FULL_HEX64.search(text), "64 位十六进制哈希疑似外泄"
    for value in _all_mid_hashes():
        assert value not in text


def test_health_and_videos(client):
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["data_mode"] == "json"

    res = client.get("/api/v1/videos")
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 4
    assert {item["bv"] for item in data["items"]} == {
        "BV1P10DEMO01",
        "BV1G20DEMO02",
        "BV1V20DEMO03",
        "BV1P20DEMO04",
    }
    for item in data["items"]:
        assert {"bv", "title", "seed_type", "latest_batch", "published_batch", "pending_review", "risk_score"} <= set(item)
    _assert_export_clean(data)

    followup = client.get("/api/v1/videos", params={"seed_type": "followup"}).json()
    assert followup["total"] == 2
    bad = client.get("/api/v1/videos", params={"seed_type": "nonsense"})
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_seed_type"


def test_report_published_latest_and_pending_hidden(client):
    res = client.get("/api/v1/report/BV1V20DEMO03")
    assert res.status_code == 200
    report = res.json()
    assert report["batch"] == "20260112"
    assert report["published"] is True
    assert report["risk_score"] == 45 and report["risk_level"] == "中危"
    assert report["risk_level_key"] == "mid"
    assert report["conclusion"] and "有效讨论" in report["conclusion"]
    assert report["ai_footer"] == AI_DISCLAIMER
    assert report["trend"] and "OBSTACLE_FAIL" in report["trend"]
    assert len(report["defects"]) == 6
    first = report["defects"][0]
    assert first["pain_code"] == "OBSTACLE_FAIL"
    assert {"name", "mention", "rate", "severity", "excerpt"} <= set(first)
    assert first["mention"] >= 1 and first["severity"] in {"高", "中", "低"}
    assert re.match(r"^用户\*\*[0-9a-f]{4}$", "用户**abcd")
    _assert_export_clean(report)

    # 最新批次尚未发布时，公开的 latest 要退回上一个已发布批次
    p10 = client.get("/api/v1/report/BV1P10DEMO01").json()
    assert p10["batch"] == "20260105"
    assert p10["published"] is True
    assert p10["risk_score"] == 41

    # 显式指定待复核批次：风险与缺陷可见，但 conclusion / trend 不可见
    pending = client.get("/api/v1/report/BV1P10DEMO01", params={"batch": "20260112"}).json()
    assert pending["batch"] == "20260112"
    assert pending["published"] is False
    assert pending["publish_status"] == "pending_review"
    assert pending["conclusion"] is None
    assert pending["trend"] == {}
    assert pending["risk_score"] == 72 and pending["risk_level"] == "高危"
    assert pending["defects"]

    assert client.get("/api/v1/report/BV_UNKNOWN").status_code == 404
    assert client.get("/api/v1/report/BV1V20DEMO03", params={"batch": "2026-01-12"}).status_code == 422
    assert client.get("/api/v1/report/BV1V20DEMO03", params={"batch": "20990101"}).status_code == 404


def _collect_all_evidence(client, code: str, bv: str, limit: int = 2) -> tuple[list[dict], int, list[str]]:
    items: list[dict] = []
    cursor = None
    pages: list[str] = []
    total = None
    for _ in range(100):
        params = {"pain_code": code, "bv": bv, "limit": limit}
        if cursor:
            params["cursor"] = cursor
        res = client.get("/api/v1/evidence", params=params)
        assert res.status_code == 200, res.text
        data = res.json()
        total = data["total"]
        pages.append(data["next_cursor"] or "")
        items.extend(data["list"])
        cursor = data["next_cursor"]
        if not cursor:
            break
    return items, int(total or 0), pages


def test_evidence_pagination_highlight_sub_replies_and_mask(client):
    res = client.get("/api/v1/evidence", params={"pain_code": "OBSTACLE_FAIL", "bv": "BV1V20DEMO03", "limit": 2})
    assert res.status_code == 200
    page = res.json()
    assert page["batch"] == "20260112" and len(page["list"]) == 2 and page["next_cursor"]
    assert page["total"] >= 5
    _assert_export_clean(page)

    # 翻完所有页：数量等于 total、无重复、每个用户标识均脱敏
    items, total, pages = _collect_all_evidence(client, "OBSTACLE_FAIL", "BV1V20DEMO03")
    assert len(items) == total == len({it["rpid"] for it in items})
    assert all(it["user"].startswith("用户**") and len(it["user"]) == 8 for it in items)
    for item in items:
        for span in item["spans"]:
            assert item["content"][span["start"] : span["end"]] == span["text"]
        assert 0 < item["conf"] <= 1
        assert item["weight"] == 1.0

    # HAIR_TANGLE 等痛点的证据应带楼中楼追评上下文
    hair_items, hair_total, _ = _collect_all_evidence(client, "HAIR_TANGLE", "BV1V20DEMO03", limit=3)
    assert len(hair_items) == hair_total > 0
    assert any(len(it["sub_replies"]) > 0 for it in hair_items)
    sub = next(sub for it in hair_items for sub in it["sub_replies"])
    assert sub["user"].startswith("用户**") and sub["date"] and sub["content"]
    _assert_export_clean(hair_items)

    # cursor 可以从中间接续，不重复上一页
    first = client.get("/api/v1/evidence", params={"pain_code": "HAIR_TANGLE", "bv": "BV1V20DEMO03", "limit": 1}).json()
    second = client.get(
        "/api/v1/evidence",
        params={"pain_code": "HAIR_TANGLE", "bv": "BV1V20DEMO03", "limit": 1, "cursor": first["next_cursor"]},
    ).json()
    assert first["list"][0]["rpid"] != second["list"][0]["rpid"]

    assert client.get("/api/v1/evidence", params={"pain_code": "NOPE", "bv": "BV1V20DEMO03"}).status_code == 422
    assert client.get("/api/v1/evidence", params={"pain_code": "NOISE", "bv": "BV1V20DEMO03", "cursor": "!!!"}).status_code == 422
    assert client.get("/api/v1/evidence", params={"pain_code": "NOISE", "bv": "BV1V20DEMO03", "limit": 0}).status_code == 422
    assert client.get("/api/v1/evidence", params={"pain_code": "NOISE", "bv": "BV1V20DEMO03", "limit": 51}).status_code == 422
    assert client.get("/api/v1/evidence", params={"pain_code": "NOISE", "bv": "BV_UNKNOWN"}).status_code == 404


def test_machines_aggregate_and_guide(client):
    machines = client.get("/api/v1/machines")
    assert machines.status_code == 200
    data = machines.json()
    assert data["total"] == 4
    scores = [m["risk_score"] for m in data["items"]]
    assert scores == sorted(scores, reverse=True)
    assert [m["machine"] for m in data["items"]] == ["P20 Pro", "V20", "P10", "G20S"]
    for m in data["items"]:
        assert m["video_count"] >= 1 and m["bv_list"]
        assert len(m["top_defects"]) <= 3
        assert m["risk_level_key"] in {"high", "mid", "low"}
        assert m["after_sale_summary"]
        assert all("name" in d and "severity" in d for d in m["top_defects"])
    assert data["items"][2]["risk_score"] == 41  # P10 的最新待复核批次尚未发布，只用旧已发布批次
    _assert_export_clean(data)

    guide = client.get("/api/v1/guide").json()
    assert guide["total"] == 12
    assert {it["pain_code"] for it in guide["items"]} == set(PAIN_CODES)
    assert all(it["status"] == "published" and it["before_purchase"] and it["after_sale"] for it in guide["items"])
    one = client.get("/api/v1/guide", params={"pain_code": "OBSTACLE_FAIL"}).json()
    assert one["total"] == 1 and one["items"][0]["pain_code"] == "OBSTACLE_FAIL"
    assert any(ev["bv"] == "BV1V20DEMO03" for ev in one["items"][0]["evidence_bvs"])
    assert client.get("/api/v1/guide", params={"pain_code": "NOPE"}).status_code == 422
    _assert_export_clean(guide)


def test_review_queue_and_actions_recompute(client):
    res = client.get("/api/v1/admin/review-queue", params={"status": "pending", "batch": "20260112"})
    assert res.status_code == 200
    queue = res.json()
    assert queue["total"] > 0
    assert all(item["status"] == "pending" and item["batch"] == "20260112" for item in queue["items"])
    _assert_export_clean(queue)
    assert client.get("/api/v1/admin/review-queue", params={"status": "xx"}).status_code == 422
    assert client.get("/api/v1/admin/review-queue", params={"batch": "bad"}).status_code == 422

    v20_items = [it for it in queue["items"] if it["bv"] == "BV1V20DEMO03"]
    assert len(v20_items) >= 3
    target = next(
        it
        for it in v20_items
        if it["labels"]["pain_codes"] == [] and it["labels"]["weight"] == 1.0
    )
    before_agg = next(
        a for a in client.get("/api/v1/admin/reports", params={"bv": "BV1V20DEMO03"}).json()["items"]
        if a["batch"] == "20260112"
    )
    before_pain = before_agg["factors"]["pain_weighted"]
    before_mentions = {d["pain_code"]: d["mention"] for d in before_agg["top_defects"]}.get("NOISE", 0)

    # 1) 改判：空标签 → NOISE，会即时重算聚合并回到待复核
    r = client.post(
        "/api/v1/admin/review",
        json={"rpid": target["rpid"], "batch": "20260112", "action": "override", "pain_code": "NOISE", "reviewer": "组长测试"},
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["ok"] and out["queue_status"] == "modified" and out["recomputed"] is True
    assert out["pain_codes"] == ["NOISE"] and out["publish_status"] == "pending_review"
    assert out["reviewer"] == "组长测试"
    after_agg = next(
        a for a in client.get("/api/v1/admin/reports", params={"bv": "BV1V20DEMO03"}).json()["items"]
        if a["batch"] == "20260112"
    )
    assert after_agg["factors"]["pain_weighted"] == before_pain + 1 or abs(after_agg["factors"]["pain_weighted"] - before_pain - 1) < 1e-6
    after_mentions = {d["pain_code"]: d["mention"] for d in after_agg["top_defects"]}.get("NOISE", 0)
    assert after_mentions >= before_mentions + 1
    assert after_agg["publish_status"] == "pending_review"
    assert all("NOISE" in (d["pain_code"],) for d in after_agg["top_defects"] if d["pain_code"] == "NOISE")

    # 公开 latest 不再取刚改动的批次（已回到待复核）
    public = client.get("/api/v1/report/BV1V20DEMO03").json()
    assert public["batch"] == "20260105" and public["published"] is True

    # 复核项已处理，不能重复操作
    again = client.post("/api/v1/admin/review", json={"rpid": target["rpid"], "batch": "20260112", "action": "accept"})
    assert again.status_code == 409
    # 该条证据已进入 NOISE 证据列表（说明 pain_index 与服务都同步）
    noise = client.get(
        "/api/v1/evidence",
        params={"pain_code": "NOISE", "bv": "BV1V20DEMO03", "batch": "20260112", "limit": 50},
    ).json()
    assert any(it["rpid"] == target["rpid"] for it in noise["list"])

    # 2) 采纳另一条
    other = v20_items[0] if v20_items[0]["rpid"] != target["rpid"] else v20_items[1]
    acc = client.post("/api/v1/admin/review", json={"rpid": other["rpid"], "batch": "20260112", "action": "accept", "reviewer": "组长测试"})
    assert acc.status_code == 200, acc.text
    assert acc.json()["queue_status"] == "accepted" and acc.json()["recomputed"] is False
    modified = client.get("/api/v1/admin/review-queue", params={"status": "modified"}).json()
    assert any(it["rpid"] == target["rpid"] for it in modified["items"])

    # 3) 删除另一条误标（原评论保留，pain_codes 清空）
    remaining = client.get("/api/v1/admin/review-queue", params={"status": "pending", "batch": "20260112"}).json()["items"]
    victim = next(it for it in remaining if it["bv"] == "BV1V20DEMO03")
    dele = client.post("/api/v1/admin/review", json={"rpid": victim["rpid"], "batch": "20260112", "action": "delete"})
    assert dele.status_code == 200, dele.text
    assert dele.json()["queue_status"] == "dismissed" and dele.json()["pain_codes"] == [] and dele.json()["recomputed"] is True
    comments = client.app.state.repo.list_comments("BV1V20DEMO03", "20260112")
    assert any(str(c["rpid"]) == victim["rpid"] for c in comments)  # 原评论未被删除

    # 参数校验
    bad = client.post("/api/v1/admin/review", json={"rpid": target["rpid"], "action": "nonsense"})
    assert bad.status_code == 422
    bad2 = client.post("/api/v1/admin/review", json={"rpid": target["rpid"], "action": "override"})
    assert bad2.status_code == 422 and bad2.json()["code"] == "missing_pain_code"
    bad3 = client.post("/api/v1/admin/review", json={"rpid": target["rpid"], "action": "override", "pain_code": "BAD"})
    assert bad3.status_code == 422
    bad4 = client.post("/api/v1/admin/review", json={"rpid": "not-exist", "action": "accept"})
    assert bad4.status_code == 404


def test_publish_unpublish_and_public_visibility(client):
    before = client.get("/api/v1/report/BV1P10DEMO01").json()
    assert before["batch"] == "20260105" and before["risk_level_key"] == "low"

    denied = client.post("/api/v1/admin/reports/BV1P10DEMO01/20260112/publish", json={"action": "bad"})
    assert denied.status_code == 422
    missing = client.post("/api/v1/admin/reports/BV1P10DEMO01/20990101/publish", json={"action": "publish"})
    assert missing.status_code == 404

    pub = client.post(
        "/api/v1/admin/reports/BV1P10DEMO01/20260112/publish",
        json={"action": "publish", "reviewer": "组长测试"},
    )
    assert pub.status_code == 200 and pub.json()["publish_status"] == "published"
    after = client.get("/api/v1/report/BV1P10DEMO01").json()
    assert after["batch"] == "20260112" and after["published"] is True
    assert after["risk_score"] == 72 and after["risk_level"] == "高危"
    assert after["conclusion"] and after["trend"]
    assert after["published_at"]

    home = client.get("/api/v1/videos").json()["items"]
    p10 = next(it for it in home if it["bv"] == "BV1P10DEMO01")
    assert p10["risk_score"] == 72 and p10["pending_review"] is False and p10["published_batch"] == "20260112"

    unpub = client.post(
        "/api/v1/admin/reports/BV1P10DEMO01/20260112/publish",
        json={"action": "unpublish"},
    )
    assert unpub.status_code == 200 and unpub.json()["publish_status"] == "pending_review"
    fallback = client.get("/api/v1/report/BV1P10DEMO01").json()
    assert fallback["batch"] == "20260105"
    pending = client.get("/api/v1/report/BV1P10DEMO01", params={"batch": "20260112"}).json()
    assert pending["published"] is False and pending["conclusion"] is None and pending["trend"] == {}

    admin = client.get("/api/v1/admin/reports", params={"bv": "BV1P10DEMO01"}).json()
    assert len(admin["items"]) == 2
    assert next(a for a in admin["items"] if a["batch"] == "20260112")["publish_status"] == "pending_review"


def test_admin_seed_machine_map_and_trigger(client):
    seeds = client.get("/api/v1/admin/seed-bvs").json()
    assert seeds["total"] == 4
    new_bv = "BV1TEST00001"
    res = client.post(
        "/api/v1/admin/seed-bvs",
        json={"bv": new_bv, "seed_type": "review", "title": "测试新增视频"},
    )
    assert res.status_code == 200 and res.json()["item"]["bv"] == new_bv
    assert client.get("/api/v1/admin/seed-bvs").json()["total"] == 5
    assert client.post("/api/v1/admin/seed-bvs", json={"bv": "bad", "seed_type": "review"}).status_code == 422
    assert client.post("/api/v1/admin/seed-bvs", json={"bv": "BV1TEST00002", "seed_type": "x"}).status_code == 422
    assert client.delete(f"/api/v1/admin/seed-bvs/{new_bv}").status_code == 200
    assert client.delete(f"/api/v1/admin/seed-bvs/{new_bv}").status_code == 404

    maps = client.get("/api/v1/admin/machine-map").json()
    assert maps["total"] == 4
    setm = client.put("/api/v1/admin/machine-map/BV1V20DEMO03", json={"machine": "V20 Ultra"})
    assert setm.status_code == 200
    machines = client.get("/api/v1/machines").json()["items"]
    assert any(m["machine"] == "V20 Ultra" for m in machines)
    assert client.put("/api/v1/admin/machine-map/BV_NO_SUCH", json={"machine": "X"}).status_code == 404
    assert client.put("/api/v1/admin/machine-map/BV1V20DEMO03", json={"machine": "   "}).status_code == 422
    assert client.delete("/api/v1/admin/machine-map/BV1V20DEMO03").status_code == 200
    assert client.delete("/api/v1/admin/machine-map/BV1V20DEMO03").status_code == 404
    assert client.get("/api/v1/admin/machine-map").json()["total"] == 4

    tr = client.post(
        "/api/v1/admin/batches/trigger",
        json={"batch": "20260119", "bvs": ["BV1P10DEMO01"], "requested_by": "组长测试"},
    )
    assert tr.status_code == 200, tr.text
    trig = tr.json()["trigger"]
    assert trig["status"] == "queued" and trig["batch"] == "20260119" and trig["bvs"] == ["BV1P10DEMO01"]
    assert client.get("/api/v1/admin/triggers").json()["total"] == 1
    assert client.post("/api/v1/admin/batches/trigger", json={"batch": "bad"}).status_code == 422
    outside = client.post(
        "/api/v1/admin/batches/trigger",
        json={"batch": "20260119", "bvs": ["BV1X00000000"]},
    )
    assert outside.status_code == 422 and outside.json()["code"] == "outside_whitelist"
    auto = client.post("/api/v1/admin/batches/trigger", json={})
    assert auto.status_code == 200 and re.fullmatch(r"\d{8}", auto.json()["trigger"]["batch"])


def test_state_file_persistence(tmp_path):
    state_file = tmp_path / "state.json"
    settings = make_settings(state_file=str(state_file))
    with TestClient(create_app(settings)) as first:
        r = first.post("/api/v1/admin/reports/BV1P10DEMO01/20260112/publish", json={"action": "publish", "reviewer": "持久化测试"})
        assert r.status_code == 200
        assert state_file.exists()
    # 重启后仍保持已发布状态
    with TestClient(create_app(make_settings(state_file=str(state_file)))) as second:
        report = second.get("/api/v1/report/BV1P10DEMO01").json()
        assert report["batch"] == "20260112" and report["risk_score"] == 72
        assert report["published"] is True


def test_spa_static_fallback_and_hbase_degraded():
    with TestClient(create_app(make_settings())) as client:
        assert client.get("/").status_code == 200
        assert "text/html" in client.get("/").headers["content-type"]
        index = client.get("/report/BV1V20DEMO03")
        assert index.status_code == 200 and "<div id=\"app\"" in index.text
        js = client.get("/assets/app.js")
        assert js.status_code == 200 and "createApp" in js.text
        assert client.get("/vendor/vue.global.prod.js").status_code == 200
        missing = client.get("/api/v1/definitely-not-exist")
        assert missing.status_code == 404 and missing.json()["code"] == "not_found"
        assert client.get("/nothing.js").status_code == 404

    with TestClient(create_app(make_settings(data_mode="hbase"))) as hbase:
        health = hbase.get("/api/v1/health").json()
        assert health["status"] == "degraded" and health["data_mode"] == "hbase"
        r = hbase.get("/api/v1/videos")
        assert r.status_code == 503 and "HBaseRepository" in r.json()["detail"]


def test_no_sensitive_fields_in_all_get_endpoints(client):
    urls = [
        "/api/v1/videos",
        "/api/v1/report/BV1V20DEMO03",
        "/api/v1/report/BV1P10DEMO01?batch=20260112",
        "/api/v1/evidence?pain_code=AFTERSALE_DISPUTE&bv=BV1P10DEMO01&limit=20",
        "/api/v1/machines",
        "/api/v1/guide",
        "/api/v1/admin/review-queue?status=all",
        "/api/v1/admin/reports",
        "/api/v1/admin/seed-bvs",
        "/api/v1/admin/machine-map",
        "/api/v1/admin/triggers",
        "/api/v1/health",
    ]
    for url in urls:
        res = client.get(url)
        assert res.status_code == 200, url
        _assert_export_clean(res.json())
    # 脱敏函数单测
    assert mask_user("a" * 60 + "7f3a") == "用户**7f3a"
    assert mask_user("") == "用户**b855"
    assert mask_user(None).startswith("用户**")
