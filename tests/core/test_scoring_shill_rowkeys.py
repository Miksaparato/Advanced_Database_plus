from __future__ import annotations

import math
import re

import pytest

from stone_core.contracts import AFTERSALE_CODES
from stone_core.hbase_plans import agg_plan, comment_ai_plan, comment_b_plan, pain_index_plans, review_queue_plan
from stone_core.labeling import label_comment
from stone_core.pain_dict import load_pain_dict
from stone_core.rowkeys import (
    agg_rowkey,
    comment_rowkey,
    danmaku_rowkey,
    pain_index_rowkey,
    salt_hex,
    review_queue_rowkey,
)
from stone_core.scoring import (
    combine_factors,
    compute_diff,
    compute_factors,
    compute_metrics,
    compute_trend,
    credibility_from_factors,
    risk_score_from_factors,
)
from stone_core.shill import (
    compute_user_shill_features,
    hamming64,
    normalize_shill_features,
    simhash64,
)


@pytest.fixture(scope="module")
def pd():
    return load_pain_dict()


def _labeled(text, pd, mid="a" * 64, ctime=1700000000, bv="BV1P10DEMO01", rpid="1", reply_type="main", like=0):
    r = label_comment(text, pd)
    return {
        "bv": bv,
        "batch": "20260105",
        "rpid": rpid,
        "reply_type": reply_type,
        "mid_hash": mid,
        "ctime": ctime,
        "like": like,
        "content": r.content,
        "sentiment": r.sentiment,
        "pain_codes": list(r.pain_codes),
        "conf": r.conf,
        "is_ad": r.is_ad,
        "ad_type": r.ad_type,
        "shill_score": r.shill_score,
        "risk": r.risk,
        "evidence": r.evidence_json,
        "invalid": r.invalid,
        "weight": r.weight,
        "review_reasons": list(r.review_reasons),
    }


def test_simhash_near_duplicates_and_far_texts():
    base = "这款扫地机真的太好用了，强烈推荐大家购买"
    # 标点 / 空白差异在 normalize_for_simhash 阶段已经被消除，距离为 0。
    near = "这款扫地机真的太好用了！强烈推荐大家购买！"
    far = "用了两周避障就翻车，天天撞墙还卡沙发底下，太失望了"
    assert hamming64(simhash64(base), simhash64(base)) == 0
    assert hamming64(simhash64(base), simhash64(near)) == 0
    assert hamming64(simhash64(base), simhash64(far)) > 3
    assert simhash64("！！！") == 0


def test_shill_formula_and_thresholds():
    f = normalize_shill_features(max_daily=20, f2=1, f3=1, max_5min=10)
    assert f["f1"] == f["f2"] == f["f3"] == f["f4"] == 1.0
    assert f["shill_score"] == 1.0
    f = normalize_shill_features(max_daily=21, f2=0, f3=1, max_5min=21)
    assert f["shill_score"] == pytest.approx(0.7)
    f0 = normalize_shill_features(0, 0, 0, 0)
    assert f0["shill_score"] == 0
    assert normalize_shill_features(10, 0, 0, 0)["f1"] == 0.5


def test_user_features_f2_f3_and_burst(pd):
    records = []
    # 两个账号在 5 分钟内各发 21 条相同模板，覆盖两个 bv → f1=f2=f3=f4=1
    template = "这款扫地机真的太好用了，强烈推荐！"
    for uid, user in enumerate(("u" * 64, "v" * 64)):
        for i in range(21):
            records.append(
                {
                    "bv": "BV1P10DEMO01" if i < 11 else "BV1G20DEMO02",
                    "rpid": str(100 + uid * 100 + i),
                    "mid_hash": user,
                    "content": template,
                    "ctime": 1700000000 + i * 10,
                    "reply_type": "main",
                }
            )
    # 另一个独立用户只发 1 条，不应被误判
    records.append(
        {"bv": "BV1P10DEMO01", "rpid": "999", "mid_hash": "w" * 64, "content": "扫得干净，很满意", "ctime": 1700000000}
    )
    feats = compute_user_shill_features(records)
    assert feats["u" * 64]["shill_score"] == pytest.approx(1.0)
    assert feats["u" * 64]["f2"] == 1.0
    assert feats["u" * 64]["f3"] == 1.0
    assert feats["v" * 64]["shill_flag"] is True
    assert feats["w" * 64]["shill_flag"] is False
    assert feats["w" * 64]["shill_score"] < 0.5


def test_risk_formula_exact_and_boundaries():
    factors = {
        "total": 100,
        "valid_n": 80,
        "neg_count": 40,
        "aftersale_weighted": 16.0,
        "pain_weighted": 20.0,
        "followup_worse": 0.5,
        "neg_rate": 0.5,
        "aftersale_ratio": 0.2,
        "pain_density": 0.25,
    }
    raw = 100 * (0.4 * 0.5 + 0.3 * min(1, 2 * 0.2) + 0.2 * min(1, 0.25 / 0.25) + 0.1 * 0.5)
    score, level, key = risk_score_from_factors(factors)
    assert score == round(raw)
    assert level == "中危" and key == "mid"
    assert risk_score_from_factors({**factors, "neg_rate": 1, "aftersale_ratio": 1, "pain_density": 1, "followup_worse": 1})[:2] == (100, "高危")
    assert risk_score_from_factors({**factors, "neg_rate": 0, "aftersale_ratio": 0, "pain_density": 0, "followup_worse": 0})[:2] == (0, "低危")
    assert credibility_from_factors({"total": 100, "valid_n": 80}) == pytest.approx(0.8 * math.log10(81) / 3, abs=0.001)
    assert credibility_from_factors({"total": 0, "valid_n": 0}) == 0.0


def test_compute_metrics_and_trend(pd):
    recs = [
        _labeled("基站漏水了，售后还扯皮踢皮球", pd, mid="a" * 64, rpid="1", like=10),
        _labeled("售后太差，客服一直推诿不处理", pd, mid="b" * 64, rpid="2"),
        _labeled("拖不干净，边角有残留和水痕", pd, mid="c" * 64, rpid="3"),
        _labeled("扫得干净，很省心，挺满意的", pd, mid="d" * 64, rpid="4"),
        _labeled("领券下单更便宜，加微信有隐藏优惠", pd, mid="e" * 64, rpid="5"),
        _labeled("会不会漏水啊？有点担心", pd, mid="f" * 64, rpid="6"),
        _labeled("基站开始漏水，客服还是推诿扯皮", pd, mid="g" * 64, rpid="7", reply_type="sub"),
    ]
    metrics = compute_metrics(recs, pain_dict=pd)
    f = metrics["factors"]
    assert f["total"] == 7
    assert f["invalid_n"] == 1 and f["valid_n"] == 6
    assert f["neg_count"] == 4  # rpid 1,2,3,7
    assert f["sub_valid_n"] == 1 and f["sub_neg_count"] == 1
    assert metrics["top_defects"][0]["pain_code"] in {"AFTERSALE_DISPUTE", "BASESTATION_LEAK"}
    assert all({"severity", "mention", "excerpt", "name"} <= set(d) for d in metrics["top_defects"])
    assert "本视频 6 条有效讨论" in metrics["conclusion"]
    assert "AI" not in metrics["conclusion"]
    assert metrics["credibility"] == credibility_from_factors(f)

    prev = recs[:4]
    curr = recs[:4] + [_labeled("最近基站漏水更严重了，售后还是扯皮", pd, mid="h" * 64, rpid="8", reply_type="sub")]
    diff = compute_diff(prev, curr)
    assert diff["added"] == ["8"]
    assert diff["removed"] == []
    trend = compute_trend(prev, curr, pd)
    assert trend["BASESTATION_LEAK"]["curr"] > trend["BASESTATION_LEAK"]["prev"]
    assert trend["BASESTATION_LEAK"]["direction"] == "up"
    assert trend["BASESTATION_LEAK"]["note"] in {"新增差评集中在追评", "新增差评集中在主评", "主评与追评均有新增", "较上期上升"}
    first = compute_trend(None, curr, pd)
    assert first["BASESTATION_LEAK"]["note"] == "首次研判，无上期基线"


def test_combine_factors_machine_aggregation():
    a = {"total": 10, "valid_n": 8, "invalid_n": 2, "shill_n": 1, "ad_n": 1, "neg_count": 4,
         "aftersale_weighted": 2.0, "pain_weighted": 4.0, "sub_valid_n": 2, "sub_neg_count": 1,
         "new_added_valid_n": 3, "new_bad_count": 1}
    b = {"total": 10, "valid_n": 6, "invalid_n": 4, "shill_n": 2, "ad_n": 2, "neg_count": 3,
         "aftersale_weighted": 1.0, "pain_weighted": 2.0, "sub_valid_n": 0, "sub_neg_count": 0,
         "new_added_valid_n": 0, "new_bad_count": 0}
    combined = combine_factors([a, b])
    assert combined["valid_n"] == 14 and combined["neg_count"] == 7
    assert combined["neg_rate"] == 0.5
    assert combined["pain_density"] == pytest.approx(6.0 / 14, abs=1e-4)
    score, _, _ = risk_score_from_factors(combined)
    assert 0 <= score <= 100


def test_rowkeys_formats_and_plans(pd):
    assert re.fullmatch(r"[0-9a-f]{2}", salt_hex("BV1P10DEMO01", 123))
    assert salt_hex("BV1P10DEMO01", 123) == salt_hex("BV1P10DEMO01", 123)
    assert comment_rowkey("BV1P10DEMO01", "20260105", 123).count("|") == 3
    assert danmaku_rowkey("BV1P10DEMO01", 12, 99) == f"{salt_hex('BV1P10DEMO01', 99)}|BV1P10DEMO01|0000000012|99"
    assert pain_index_rowkey("NOISE", "BV1P10DEMO01", "20260105", 123).startswith("NOISE|")
    assert agg_rowkey("BV1P10DEMO01", "20260105") == "BV1P10DEMO01|20260105"
    assert review_queue_rowkey("20260105", 123) == "20260105|123"

    rec = _labeled("基站漏水了，售后还扯皮", pd, rpid="123")
    result = label_comment(rec["content"], pd)
    b_plan = comment_b_plan({**rec, "like": 3, "root": None, "parent": None})
    assert b_plan["table"] == "ns_stone:t_comment"
    assert b_plan["row_key"] == comment_rowkey("BV1P10DEMO01", "20260105", "123")
    assert b_plan["cells"]["b:content"] == rec["content"]
    ai_plan = comment_ai_plan(rec, result)
    assert set(ai_plan["cells"]) >= {"a:pain_codes", "a:sentiment", "a:is_ad", "a:shill_score", "a:conf", "a:evidence"}
    idx = pain_index_plans(rec, result)
    assert len(idx) == len(result.pain_codes)
    assert all(p["row_key"].split("|")[0] in AFTERSALE_CODES | {"BASESTATION_LEAK"} for p in idx)
    queue = review_queue_plan(rec, result)
    assert queue is None  # 这条评论置信度高且不涉及软广/水军
    low = label_comment("刚买的时候好用，但是后来坏了", pd)
    assert review_queue_plan({**rec, "rpid": "124"}, low)["row_key"] == "20260105|124"
    ap = agg_plan("BV1P10DEMO01", "20260105", compute_metrics([rec], pain_dict=pd), "2026-01-05T12:00:00+08:00")
    assert ap["cells"]["g:publish_status"] == "pending_review"
    assert "g:factors" in ap["cells"]
