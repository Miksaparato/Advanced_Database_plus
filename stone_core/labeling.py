"""单条评论的 v1 规则打标：情感 + 痛点 + 软广 + 水军阈值 + 复核原因。

统一的 ``label_comment`` 会被 Spark UDF、本地演示管线以及后端人工改判后的重算复用。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from .ads import AdResult, detect_ad
from .contracts import (
    INVALID_WEIGHT,
    LOW_CONF_THRESHOLD,
    PAIN_CODE_SET,
    PAIN_CODES,
    SHILL_SUSPECT_THRESHOLD,
    SHILL_THRESHOLD,
)
from .pain_dict import PainDict, find_keyword_hits, load_pain_dict
from .sentiment import SentimentResult, analyze_sentiment, is_negated, is_speculative
from .textnorm import normalize_text


@dataclass(frozen=True)
class PainMention:
    code: str
    keyword: str
    start: int
    end: int
    negated: bool
    speculative: bool
    excerpt: str

    def to_evidence(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "keyword": self.keyword,
            "start": self.start,
            "end": self.end,
            "excerpt": self.excerpt,
        }


@dataclass(frozen=True)
class LabelResult:
    content: str
    sentiment: str
    sentiment_conf: float
    conf: float
    pain_codes: tuple[str, ...]
    evidence: tuple[dict[str, Any], ...]
    raw_mentions: tuple[PainMention, ...]
    is_ad: bool
    ad_type: str | None
    ad_confidence: float
    shill_score: float
    shill_flag: bool
    shill_suspect: bool
    risk: float
    weight: float
    invalid: bool
    review_reasons: tuple[str, ...] = field(default_factory=tuple)

    @property
    def evidence_json(self) -> str:
        return json.dumps(list(self.evidence), ensure_ascii=False, separators=(",", ":"))

    @property
    def pain_codes_csv(self) -> str:
        return ",".join(self.pain_codes)

    def queue_labels(self) -> dict[str, Any]:
        labels: dict[str, Any] = {
            "pain_codes": list(self.pain_codes),
            "sentiment": self.sentiment,
            "is_ad": self.is_ad,
            "ad_type": self.ad_type,
            "shill_score": self.shill_score,
            "conf": self.conf,
            "weight": self.weight,
        }
        if self.review_reasons:
            labels["reasons"] = list(self.review_reasons)
        return labels


def _clause_bounds_local(text: str, start: int, end: int) -> tuple[int, int]:
    delims = set("，,。！？!?；;…\n")
    left = start
    while left > 0 and text[left - 1] not in delims:
        left -= 1
    right = end
    while right < len(text) and text[right] not in delims:
        right += 1
    return left, right


def make_excerpt(text: str, start: int, end: int, max_len: int = 80) -> str:
    """取命中所在分句；分句太长时围绕命中词截取，保留原文字符（不重新拼接）。"""
    left, right = _clause_bounds_local(text, start, end)
    clause = text[left:right].strip()
    if len(clause) <= max_len:
        return clause
    half = max(8, (max_len - (end - start)) // 2)
    new_start = max(left, start - half)
    new_end = min(right, new_start + max_len)
    if new_end - new_start < max_len:
        new_start = max(left, new_end - max_len)
    return text[new_start:new_end].strip()


def extract_pain_mentions(text: str, pain_dict: PainDict) -> list[PainMention]:
    mentions: list[PainMention] = []
    for hit in find_keyword_hits(text, pain_dict):
        mentions.append(
            PainMention(
                code=hit.code,
                keyword=hit.keyword,
                start=hit.start,
                end=hit.end,
                negated=is_negated(text, hit.start, hit.end),
                speculative=is_speculative(text, hit.start, hit.end),
                excerpt=make_excerpt(text, hit.start, hit.end),
            )
        )
    return mentions


def label_comment(
    text: str,
    pain_dict: PainDict | None = None,
    shill_score: float = 0.0,
) -> LabelResult:
    """对单条评论文本打标（不需要用户级水军特征，水军分由外部传入）。"""
    pd = pain_dict or load_pain_dict()
    content = normalize_text(text)
    sent: SentimentResult = analyze_sentiment(content)
    mentions = extract_pain_mentions(content, pd)
    raw_unnegated = [m for m in mentions if not m.negated and not m.speculative]

    label = sent.label
    conf = sent.confidence
    # 混合情感或词典未覆盖但确有非否定痛点词 → 判为负面试探，置信度压低送复核。
    if label == "neutral" and raw_unnegated and sent.negative_score >= sent.positive_score:
        label = "neg"
        conf = round(min(0.59, max(0.45, 0.5 + 0.03 * len(raw_unnegated))), 3)
    # 原本就明确负面并命中痛点：痛点证据提升置信度。
    if label == "neg" and sent.label == "neg" and raw_unnegated:
        conf = max(conf, 0.82)

    effective = raw_unnegated if label == "neg" else []
    effective_codes = {m.code for m in effective}
    ordered_codes = tuple(code for code in PAIN_CODES if code in effective_codes)
    evidence = tuple(m.to_evidence() for m in effective)

    ad: AdResult = detect_ad(content)
    shill_score = round(float(shill_score or 0.0), 4)
    shill_flag = shill_score >= SHILL_THRESHOLD
    shill_suspect = SHILL_SUSPECT_THRESHOLD <= shill_score < SHILL_THRESHOLD
    invalid = shill_flag or ad.is_ad
    weight = INVALID_WEIGHT if invalid else 1.0

    if label == "neg":
        if effective:
            pd_by_code = pd.by_code()
            risk = max(pd_by_code[m.code].weight for m in effective) / 1.5
        else:
            risk = 0.4
    elif label == "neutral":
        risk = 0.0
    else:
        risk = 0.0
    risk = round(min(1.0, risk), 3)

    reasons: list[str] = []
    if conf < LOW_CONF_THRESHOLD:
        reasons.append("low_conf")
    if shill_suspect:
        reasons.append("shill_suspect")
    if ad.is_ad:
        reasons.append("ad_review")

    return LabelResult(
        content=content,
        sentiment=label,
        sentiment_conf=sent.confidence,
        conf=round(float(conf), 3),
        pain_codes=ordered_codes,
        evidence=evidence,
        raw_mentions=tuple(mentions),
        is_ad=ad.is_ad,
        ad_type=ad.ad_type,
        ad_confidence=ad.confidence,
        shill_score=shill_score,
        shill_flag=shill_flag,
        shill_suspect=shill_suspect,
        risk=risk,
        weight=weight,
        invalid=invalid,
        review_reasons=tuple(reasons),
    )


def label_danmaku(text: str, pain_dict: PainDict | None = None) -> dict[str, Any]:
    """弹幕只跑词典/情感规则，不跑水军与软广模型；返回 t_dm.cf_a 需要的字段。"""
    result = label_comment(text, pain_dict=pain_dict)
    return {
        "content": result.content,
        "pain_codes": result.pain_codes_csv,
        "sentiment": result.sentiment,
        "conf": f"{result.conf:.3f}",
    }


def normalize_pain_codes(value: Any) -> tuple[str, ...]:
    """把 HBase/API 传入的 pain_codes（逗号分隔或 list）规整为合法枚举元组。"""
    if value is None:
        return ()
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",") if part.strip()]
    else:
        items = [str(part).strip() for part in value if str(part).strip()]
    return tuple(code for code in PAIN_CODES if code in set(items) and code in PAIN_CODE_SET)
