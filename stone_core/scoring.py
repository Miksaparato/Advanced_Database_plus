"""job3 / job4 的纯 Python 口径：风险分、可信度、top_defects、conclusion、trend、diff。

所有口径与项目文档 6.6 / 6.7 对齐；实现细节（权重归一、severity 分档）在
spark/README.md 与 docs/CONTRACT_IMPLEMENTATION.md 中固化。
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from .config_paths import guide_path
from .contracts import (
    AFTERSALE_CODES,
    CREDIBILITY_WARN_THRESHOLD,
    INVALID_WEIGHT,
    PAIN_CODES,
    SHILL_THRESHOLD,
    risk_level_for,
    risk_level_key_for,
)
from .labeling import normalize_pain_codes
from .pain_dict import PainDict, load_pain_dict

SEVERITY_HIGH_RATIO = 0.66
SEVERITY_MID_RATIO = 0.33
SEVERITY_LABELS = {"high": "高", "mid": "中", "low": "低"}
NO_DEFECT_ADVICE = "可继续观察，重点关注售后条款与后续批次变化。"
NO_SAMPLE_CONCLUSION = "本批次暂无有效讨论样本，无法形成可靠结论；建议增加样本后再研判。"


def _round(value: float, digits: int = 6) -> float:
    return round(float(value), digits)


def _rpid(record: dict[str, Any]) -> str:
    return str(record.get("rpid", ""))


def _is_invalid(record: dict[str, Any]) -> bool:
    if "invalid" in record and record["invalid"] is not None:
        return bool(record["invalid"])
    shill = float(record.get("shill_score") or 0)
    return shill >= SHILL_THRESHOLD or bool(record.get("is_ad"))


def _weight(record: dict[str, Any]) -> float:
    if record.get("weight") is not None and record.get("weight") != "":
        return float(record["weight"])
    return INVALID_WEIGHT if _is_invalid(record) else 1.0


def _sentiment(record: dict[str, Any]) -> str:
    return str(record.get("sentiment") or "neutral")


def _reply_type(record: dict[str, Any]) -> str:
    return str(record.get("reply_type") or "main")


def _evidence_list(record: dict[str, Any]) -> list[dict[str, Any]]:
    value = record.get("evidence")
    if value is None:
        return []
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return [item for item in parsed if isinstance(item, dict)] if isinstance(parsed, list) else []
        except (TypeError, ValueError):
            return []
    return []


def excerpt_for_code(record: dict[str, Any], code: str, max_len: int = 80) -> str:
    for item in _evidence_list(record):
        if item.get("code") == code and item.get("excerpt"):
            return str(item["excerpt"])[:max_len]
    content = str(record.get("content") or "")
    return content[:max_len]


@lru_cache(maxsize=4)
def _load_guide_cached(path_str: str, mtime_ns: int, size: int) -> dict[str, dict[str, Any]]:
    del mtime_ns, size
    data = json.loads(Path(path_str).read_text(encoding="utf-8"))
    return {item["pain_code"]: item for item in data.get("items", [])}


def load_guide(path: str | Path | None = None) -> dict[str, dict[str, Any]]:
    target = Path(path) if path is not None else guide_path()
    stat = target.stat()
    return _load_guide_cached(str(target.resolve()), stat.st_mtime_ns, stat.st_size)


def _advice_map(guide: dict[str, dict[str, Any]] | None) -> dict[str, str]:
    guide = guide if guide is not None else load_guide()
    return {code: str(item.get("advice") or "") for code, item in guide.items()}


def _mention_counts(records: Iterable[dict[str, Any]]) -> dict[str, float]:
    counts: dict[str, float] = {}
    for rec in records:
        codes = normalize_pain_codes(rec.get("pain_codes"))
        if not codes:
            continue
        weight = _weight(rec)
        for code in codes:
            counts[code] = counts.get(code, 0.0) + weight
    return counts


def compute_factors(
    records: list[dict[str, Any]],
    prev_records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """计算 risk 公式的全部输入；可被机型级聚合直接相加复用。"""
    total = len(records)
    invalid = [rec for rec in records if _is_invalid(rec)]
    valid = [rec for rec in records if not _is_invalid(rec)]
    valid_n = len(valid)

    shill_n = sum(1 for rec in records if float(rec.get("shill_score") or 0) >= SHILL_THRESHOLD)
    ad_n = sum(1 for rec in records if bool(rec.get("is_ad")))
    invalid_n = len(invalid)

    neg_count = sum(1 for rec in valid if _sentiment(rec) == "neg")

    mentions = _mention_counts(records)
    pain_weighted = sum(mentions.values())
    aftersale_weighted = sum(mentions.get(code, 0.0) for code in AFTERSALE_CODES)

    sub_valid = [rec for rec in valid if _reply_type(rec) == "sub"]
    sub_neg_count = sum(1 for rec in sub_valid if _sentiment(rec) == "neg")
    sub_neg_rate = (sub_neg_count / len(sub_valid)) if sub_valid else 0.0

    new_added_valid_n = 0
    new_bad_count = 0
    if prev_records is not None:
        prev_ids = {_rpid(rec) for rec in prev_records}
        added_valid = [rec for rec in valid if _rpid(rec) not in prev_ids]
        new_added_valid_n = len(added_valid)
        new_bad_count = sum(1 for rec in added_valid if _sentiment(rec) == "neg")
    new_bad_rate = (new_bad_count / new_added_valid_n) if new_added_valid_n else 0.0
    followup_worse = max(sub_neg_rate, new_bad_rate)

    neg_rate = (neg_count / valid_n) if valid_n else 0.0
    aftersale_ratio = (aftersale_weighted / valid_n) if valid_n else 0.0
    pain_density = (pain_weighted / valid_n) if valid_n else 0.0

    return {
        "total": total,
        "valid_n": valid_n,
        "invalid_n": invalid_n,
        "shill_n": shill_n,
        "ad_n": ad_n,
        "neg_count": neg_count,
        "aftersale_weighted": _round(aftersale_weighted),
        "pain_weighted": _round(pain_weighted),
        "sub_valid_n": len(sub_valid),
        "sub_neg_count": sub_neg_count,
        "sub_neg_rate": _round(sub_neg_rate),
        "new_added_valid_n": new_added_valid_n,
        "new_bad_count": new_bad_count,
        "new_bad_rate": _round(new_bad_rate),
        "followup_worse": _round(followup_worse),
        "neg_rate": _round(neg_rate),
        "aftersale_ratio": _round(aftersale_ratio),
        "pain_density": _round(pain_density),
    }


def risk_score_from_factors(factors: dict[str, Any]) -> tuple[int, str, str]:
    """项目文档 6.6 唯一公式；返回 (整数分, 中文等级, high/mid/low)。"""
    raw = 100.0 * (
        0.40 * float(factors.get("neg_rate", 0.0))
        + 0.30 * min(1.0, 2.0 * float(factors.get("aftersale_ratio", 0.0)))
        + 0.20 * min(1.0, float(factors.get("pain_density", 0.0)) / 0.25)
        + 0.10 * float(factors.get("followup_worse", 0.0))
    )
    score = int(round(max(0.0, min(100.0, raw))))
    return score, risk_level_for(score), risk_level_key_for(score)


def credibility_from_factors(factors: dict[str, Any]) -> float:
    total = int(factors.get("total", 0))
    valid_n = int(factors.get("valid_n", 0))
    if total <= 0 or valid_n <= 0:
        return 0.0
    valid_share = valid_n / total
    completeness = min(1.0, math.log10(valid_n + 1) / 3.0)
    return round(valid_share * completeness, 3)


def combine_factors(factors_list: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """机型级聚合：所有计数项相加后按同一公式重算比率，而不是平均各视频风险分。"""
    combined: dict[str, Any] = {
        "total": 0,
        "valid_n": 0,
        "invalid_n": 0,
        "shill_n": 0,
        "ad_n": 0,
        "neg_count": 0,
        "aftersale_weighted": 0.0,
        "pain_weighted": 0.0,
        "sub_valid_n": 0,
        "sub_neg_count": 0,
        "new_added_valid_n": 0,
        "new_bad_count": 0,
    }
    for f in factors_list:
        for key in ("total", "valid_n", "invalid_n", "shill_n", "ad_n", "neg_count", "sub_valid_n", "sub_neg_count", "new_added_valid_n", "new_bad_count"):
            combined[key] += int(f.get(key, 0) or 0)
        combined["aftersale_weighted"] += float(f.get("aftersale_weighted", 0.0) or 0.0)
        combined["pain_weighted"] += float(f.get("pain_weighted", 0.0) or 0.0)
    valid_n = combined["valid_n"]
    combined["aftersale_weighted"] = _round(combined["aftersale_weighted"])
    combined["pain_weighted"] = _round(combined["pain_weighted"])
    combined["sub_neg_rate"] = _round(combined["sub_neg_count"] / combined["sub_valid_n"]) if combined["sub_valid_n"] else 0.0
    combined["new_bad_rate"] = _round(combined["new_bad_count"] / combined["new_added_valid_n"]) if combined["new_added_valid_n"] else 0.0
    combined["followup_worse"] = _round(max(combined["sub_neg_rate"], combined["new_bad_rate"]))
    combined["neg_rate"] = _round(combined["neg_count"] / valid_n) if valid_n else 0.0
    combined["aftersale_ratio"] = _round(combined["aftersale_weighted"] / valid_n) if valid_n else 0.0
    combined["pain_density"] = _round(combined["pain_weighted"] / valid_n) if valid_n else 0.0
    return combined


def _severity_for(raw: float, max_raw: float) -> tuple[str, str]:
    ratio = raw / max_raw if max_raw > 0 else 0.0
    if ratio >= SEVERITY_HIGH_RATIO:
        return "高", "high"
    if ratio >= SEVERITY_MID_RATIO:
        return "中", "mid"
    return "低", "low"


def build_top_defects(
    records: list[dict[str, Any]], pain_dict: PainDict | None = None
) -> list[dict[str, Any]]:
    pd = pain_dict or load_pain_dict()
    pd_by_code = pd.by_code()
    mentions = _mention_counts(records)
    valid_n = sum(1 for rec in records if not _is_invalid(rec))
    weighted_total = sum(mentions.values())
    rows: list[dict[str, Any]] = []
    for code in PAIN_CODES:
        weighted = mentions.get(code, 0.0)
        if weighted <= 0:
            continue
        pdef = pd_by_code[code]
        raw = weighted * pdef.weight
        candidates = [
            rec
            for rec in records
            if code in normalize_pain_codes(rec.get("pain_codes"))
        ]
        # 典型摘句：点赞最高且最新的有效评论优先。
        candidates.sort(
            key=lambda rec: (
                0 if _is_invalid(rec) else 1,
                int(rec.get("like") or 0),
                int(rec.get("ctime") or 0),
            ),
            reverse=True,
        )
        excerpt = excerpt_for_code(candidates[0], code) if candidates else ""
        rows.append(
            {
                "pain_code": code,
                "name": pdef.name,
                "weight_tier": pdef.tier,
                "weight": pdef.weight,
                "mention": int(round(weighted)),
                "mention_weighted": _round(weighted, 4),
                "raw_mention": len(candidates),
                "rate": _round(weighted / valid_n, 4) if valid_n else 0.0,
                "share_of_mentions": _round(weighted / weighted_total, 4) if weighted_total else 0.0,
                "severity_raw": _round(raw, 4),
                "excerpt": excerpt,
            }
        )
    if not rows:
        return []
    order = {code: idx for idx, code in enumerate(PAIN_CODES)}
    rows.sort(key=lambda d: (-d["severity_raw"], order[d["pain_code"]]))
    max_raw = rows[0]["severity_raw"]
    for row in rows:
        label, key = _severity_for(row["severity_raw"], max_raw)
        row["severity"] = label
        row["severity_key"] = key
    return rows


def build_conclusion(
    top_defects: list[dict[str, Any]],
    factors: dict[str, Any],
    advice: dict[str, str] | None = None,
) -> str:
    valid_n = int(factors.get("valid_n", 0))
    if valid_n <= 0:
        return NO_SAMPLE_CONCLUSION
    advice = advice if advice is not None else _advice_map(None)
    neg_pct = float(factors.get("neg_rate", 0.0)) * 100
    top_names = "、".join(d["name"] for d in top_defects[:3]) or "暂无明显硬件痛点"
    aftersale_count = int(round(float(factors.get("aftersale_weighted", 0.0))))
    aftersale_defects = [d for d in top_defects if d["pain_code"] in AFTERSALE_CODES]
    snippet_source = aftersale_defects[0] if aftersale_defects else None
    if aftersale_count > 0 and snippet_source is not None:
        snippet = str(snippet_source.get("excerpt") or "暂无摘录").strip().replace("『", "“").replace("』", "”")
    elif aftersale_count > 0:
        snippet = "请查看原始评论"
    else:
        snippet = "暂无售后相关负面"
    if len(snippet) > 64:
        snippet = snippet[:64].rstrip() + "…"
    first_code = top_defects[0]["pain_code"] if top_defects else None
    advice_text = advice.get(first_code, "") if first_code else ""
    if not advice_text:
        advice_text = NO_DEFECT_ADVICE
    return (
        f"本视频 {valid_n} 条有效讨论，负面占比 {neg_pct:.1f}%；"
        f"主要痛点：{top_names}；售后相关 {aftersale_count} 条，"
        f"典型如『{snippet}』；建议：{advice_text}"
    )


def compute_metrics(
    records: list[dict[str, Any]],
    prev_records: list[dict[str, Any]] | None = None,
    pain_dict: PainDict | None = None,
    guide: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    pd = pain_dict or load_pain_dict()
    factors = compute_factors(records, prev_records)
    score, level, level_key = risk_score_from_factors(factors)
    credibility = credibility_from_factors(factors)
    top_defects = build_top_defects(records, pd)
    conclusion = build_conclusion(top_defects, factors, _advice_map(guide))
    return {
        "risk_score": score,
        "risk_level": level,
        "risk_level_key": level_key,
        "credibility": credibility,
        "sample_insufficient": credibility < CREDIBILITY_WARN_THRESHOLD,
        "conclusion": conclusion,
        "top_defects": top_defects,
        "factors": factors,
    }


def compute_diff(
    prev_records: list[dict[str, Any]], curr_records: list[dict[str, Any]]
) -> dict[str, Any]:
    prev_ids = {_rpid(rec) for rec in prev_records}
    curr_ids = {_rpid(rec) for rec in curr_records}
    added = [rpid for rpid in curr_ids if rpid not in prev_ids]
    removed = [rpid for rpid in prev_ids if rpid not in curr_ids]

    added_set = set(added)
    valid_added = [rec for rec in curr_records if _rpid(rec) in added_set and not _is_invalid(rec)]
    new_bad_count = sum(1 for rec in valid_added if _sentiment(rec) == "neg")
    return {
        "added": sorted(added),
        "removed": sorted(removed),
        "added_count": len(added),
        "removed_count": len(removed),
        "new_added_valid_n": len(valid_added),
        "new_bad_count": new_bad_count,
        "new_bad_rate": _round(new_bad_count / len(valid_added)) if valid_added else 0.0,
    }


def compute_trend(
    prev_records: list[dict[str, Any]] | None,
    curr_records: list[dict[str, Any]],
    pain_dict: PainDict | None = None,
) -> dict[str, dict[str, Any]]:
    pd = pain_dict or load_pain_dict()
    del pd
    curr_mentions = _mention_counts(curr_records)
    if prev_records is None:
        trend: dict[str, dict[str, Any]] = {}
        for code in PAIN_CODES:
            if curr_mentions.get(code, 0.0) <= 0:
                continue
            curr = int(round(curr_mentions[code]))
            trend[code] = {
                "prev": 0,
                "curr": curr,
                "delta": curr,
                "direction": "up",
                "note": "首次研判，无上期基线",
            }
        return trend

    prev_mentions = _mention_counts(prev_records)
    prev_ids = {_rpid(rec) for rec in prev_records}
    # 新增差评（有效样本）的回复类型分布，用于写出可解释的 note。
    new_by_code: dict[str, list[dict[str, Any]]] = {code: [] for code in PAIN_CODES}
    for rec in curr_records:
        if _rpid(rec) in prev_ids or _is_invalid(rec):
            continue
        if _sentiment(rec) != "neg":
            continue
        for code in normalize_pain_codes(rec.get("pain_codes")):
            new_by_code[code].append(rec)
    trend = {}
    for code in PAIN_CODES:
        prev_w = prev_mentions.get(code, 0.0)
        curr_w = curr_mentions.get(code, 0.0)
        if prev_w <= 0 and curr_w <= 0:
            continue
        prev = int(round(prev_w))
        curr = int(round(curr_w))
        if curr > prev:
            new_recs = new_by_code.get(code, [])
            sub_new = sum(1 for rec in new_recs if _reply_type(rec) == "sub")
            main_new = len(new_recs) - sub_new
            if sub_new > main_new:
                note = "新增差评集中在追评"
            elif main_new > sub_new:
                note = "新增差评集中在主评"
            elif new_recs:
                note = "主评与追评均有新增"
            else:
                note = "较上期上升"
            direction = "up"
        elif curr < prev:
            note = "较上期减少"
            direction = "down"
        else:
            note = "与上期持平"
            direction = "flat"
        trend[code] = {
            "prev": prev,
            "curr": curr,
            "delta": curr - prev,
            "direction": direction,
            "note": note,
        }
    return trend


def merge_trend_into_agg(agg: dict[str, Any], trend: dict[str, Any]) -> dict[str, Any]:
    """job4 只更新 t_agg.g.trend，不重写 job3 的其它列。"""
    updated = dict(agg)
    updated["trend"] = trend
    return updated
