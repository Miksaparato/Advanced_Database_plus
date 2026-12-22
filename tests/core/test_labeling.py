from __future__ import annotations

import json

import pytest

from stone_core.ads import detect_ad
from stone_core.labeling import label_comment
from stone_core.pain_dict import load_pain_dict
from stone_core.sentiment import analyze_sentiment, is_negated, is_speculative


@pytest.fixture(scope="module")
def pd():
    return load_pain_dict()


@pytest.mark.parametrize(
    ("text", "expected_label"),
    [
        ("这扫地机太好用了，扫得干净又省心，非常满意！", "pos"),
        ("基站底下全是水，找客服还推诿扯皮，这辈子再也不买了", "neg"),
        ("今天去公园散步了", "neutral"),
        ("不缠毛，拖得也很干净，用着很省心", "pos"),
        ("用了三个月从来没漏水，也没有异响", "pos"),
        ("避障很灵敏，导航很准，比预想的好用", "pos"),
        ("不太吵，晚上工作也能接受", "pos"),
        ("洗拖布花了不少时间", "neutral"),
        ("洗拖布的时候发现水渍很多", "neg"),
        ("集尘时噪音大，不过扫得干净，整体好用", "pos"),
        ("非常满意，特别省心，各方面都不错", "pos"),
        ("噪音比想象中小，噪音控制得也不错", "pos"),
    ],
)
def test_sentiment_basic_and_negation(text, expected_label):
    assert analyze_sentiment(text).label == expected_label


def test_negated_advantage_is_not_a_defect(pd):
    result = label_comment("养猫半年了，滚刷不缠毛，拖得也很干净", pd)
    assert result.sentiment == "pos"
    assert result.pain_codes == ()
    assert result.evidence == ()
    # 原始命中仍在 raw_mentions 中，并标记为 negated，便于审计
    assert any(m.code == "HAIR_TANGLE" and m.negated for m in result.raw_mentions)


def test_true_complaint_gets_code_span_evidence(pd):
    result = label_comment("基站底下全是水，找客服说是正常冷凝，售后还推诿踢皮球", pd)
    assert result.sentiment == "neg"
    assert "BASESTATION_LEAK" in result.pain_codes
    assert "AFTERSALE_DISPUTE" in result.pain_codes
    assert result.conf >= 0.82
    for item in result.evidence:
        start, end = item["start"], item["end"]
        assert result.content[start:end] == item["keyword"]
        assert item["excerpt"]


def test_question_and_hypothetical_are_not_counted_as_defect(pd):
    assert is_speculative("会不会漏水啊", 2)
    result = label_comment("请问这个机器会不会漏水啊？", pd)
    assert result.pain_codes == ()
    assert result.sentiment != "neg"
    result2 = label_comment("如果以后漏水了怎么办", pd)
    assert result2.pain_codes == ()


def test_mixed_comment_low_confidence_goes_to_review(pd):
    result = label_comment("刚买的时候觉得好用，但是用了两周就坏了", pd)
    # 正面与负面并存，倾向负面但置信度低
    assert result.sentiment == "neg"
    assert result.conf < 0.6
    assert "low_conf" in result.review_reasons
    assert "QUALITY_FAULT" in result.pain_codes


def test_positive_feature_noun_not_defect(pd):
    result = label_comment("售后很好，客服态度也不错，处理很及时", pd)
    assert result.sentiment == "pos"
    assert result.pain_codes == ()


@pytest.mark.parametrize(
    ("text", "expected_type"),
    [
        ("姐妹们冲，领券下单更便宜，点我主页链接有隐藏优惠", "guide"),
        ("淘宝搜石头店铺领大额券，到手价低至1999", "promote"),
        ("别买石头了，追觅吊打石头，谁买谁后悔", "deride"),
        ("想了解内购价的加微：stone999，备注暗号领券", "guide"),
    ],
)
def test_ad_detection_types(text, expected_type):
    ad = detect_ad(text)
    assert ad.is_ad
    assert ad.ad_type == expected_type
    assert ad.confidence >= 0.5


@pytest.mark.parametrize(
    "text",
    [
        "我在京东买的，售后换新很顺利",
        "直播间里说能拖地，实际效果一般",
        "优惠了不少，整体挺满意的",
        "之前用追觅，现在换石头，客观说说体验",
    ],
)
def test_non_ad_chatter_not_flagged(text):
    assert not detect_ad(text).is_ad


def test_invalid_comment_keeps_evidence_but_weight_is_0_2(pd):
    result = label_comment("售后太差了，领券下单加微信更便宜", pd)
    assert result.is_ad
    assert result.invalid
    assert result.weight == 0.2
    assert "AFTERSALE_DISPUTE" in result.pain_codes
    assert "ad_review" in result.review_reasons


def test_evidence_json_offsets_are_stable(pd):
    result = label_comment("用了两周避障就翻车，天天撞墙还卡沙发底下", pd)
    data = json.loads(result.evidence_json)
    assert {d["code"] for d in data} == {"OBSTACLE_FAIL"}
    for d in data:
        assert result.content[d["start"] : d["end"]] == d["keyword"]
