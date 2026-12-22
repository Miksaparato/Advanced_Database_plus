"""job1 的纯 Python 口径：去重、去噪、规范化、截断与 run report 计数。

Spark 作业与本地演示管线复用这里；Spark 侧只负责分布式读写与 UDF 映射。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from .contracts import PAIN_CODES  # noqa: F401 - 保持契约模块被加载
from .pain_dict import PainDict, codes_present, load_pain_dict
from .textnorm import (
    is_pure_emoji_or_symbol,
    meaningful_length,
    normalize_province,
    normalize_text,
)

SHORT_NOISE_MAX_LEN = 4


@dataclass
class CleanOutcome:
    records: list[dict[str, Any]]
    stats: dict[str, Any] = field(default_factory=dict)


def _as_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return False


def _as_optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "null"}:
        return None
    return text


def normalize_comment_record(
    record: dict[str, Any], pain_dict: PainDict, batch: str | None = None
) -> tuple[dict[str, Any] | None, str | None]:
    """返回 ``(规范记录, 丢弃原因)``；不修改输入。"""
    bv = str(record.get("bv") or "").strip()
    rpid = _as_optional_text(record.get("rpid"))
    if not bv or rpid is None:
        return None, "missing_key"
    content = normalize_text(record.get("content"))
    if not content:
        return None, "empty_content"
    if is_pure_emoji_or_symbol(content):
        return None, "pure_emoji_symbol"
    if meaningful_length(content) <= SHORT_NOISE_MAX_LEN and not codes_present(content, pain_dict):
        return None, "short_noise"

    reply_type = str(record.get("reply_type") or "main").strip().lower()
    if reply_type not in {"main", "sub"}:
        reply_type = "sub" if record.get("root") else "main"
    cleaned: dict[str, Any] = {
        "bv": bv,
        "aid": _as_int(record.get("aid")),
        "batch": batch or str(record.get("batch") or ""),
        "rpid": rpid,
        "parent": _as_optional_text(record.get("parent")),
        "root": _as_optional_text(record.get("root")),
        "reply_type": reply_type,
        "mid_hash": str(record.get("mid_hash") or "").strip().lower(),
        "ctime": _as_int(record.get("ctime")),
        "like": _as_int(record.get("like")),
        "content": content,
        "location": normalize_province(record.get("location")),
        "rcount": _as_int(record.get("rcount")),
        "is_up_reply": _as_bool(record.get("is_up_reply")),
    }
    if not cleaned["mid_hash"]:
        # mid_hash 为空时后续无法做水军聚合/脱敏，按脏数据计入 run report。
        return None, "missing_mid_hash"
    return cleaned, None


def _dedupe(
    records: Iterable[dict[str, Any]],
    key_fields: tuple[str, ...],
    quality: Any,
) -> tuple[list[dict[str, Any]], int]:
    chosen: dict[tuple[str, ...], tuple[int, dict[str, Any]]] = {}
    for idx, record in enumerate(records):
        key = tuple(str(record.get(field) or "") for field in key_fields)
        rank = quality(idx, record)
        if key not in chosen or rank > chosen[key][0]:
            chosen[key] = (rank, record)
    ordered = [pair[1] for pair in sorted(chosen.values(), key=lambda pair: pair[0][0])]
    return ordered, len(chosen)


def clean_comments(
    records: Iterable[dict[str, Any]],
    batch: str,
    pain_dict: PainDict | None = None,
) -> CleanOutcome:
    pd = pain_dict or load_pain_dict()
    raw_list = list(records)
    stats: dict[str, Any] = {
        "input": len(raw_list),
        "duplicates": 0,
        "dropped": {
            "empty_content": 0,
            "pure_emoji_symbol": 0,
            "short_noise": 0,
            "missing_key": 0,
            "missing_mid_hash": 0,
        },
        "output": 0,
    }
    # 去重键 bv+rpid；重复时保留 like 更高、其次 ctime 更新的那条。
    valid: list[dict[str, Any]] = []
    for original_index, record in enumerate(raw_list):
        bv = str(record.get("bv") or "").strip()
        rpid = _as_optional_text(record.get("rpid"))
        if not bv or rpid is None:
            stats["dropped"]["missing_key"] += 1
            continue
        enriched = dict(record)
        enriched["_original_index"] = original_index
        valid.append(enriched)

    unique, kept = _dedupe(
        valid,
        ("bv", "rpid"),
        lambda idx, rec: (_as_int(rec.get("like")), _as_int(rec.get("ctime")), idx),
    )
    stats["duplicates"] = len(valid) - kept

    output: list[dict[str, Any]] = []
    for record in unique:
        cleaned, reason = normalize_comment_record(record, pd, batch=batch)
        if reason is not None:
            stats["dropped"][reason] = stats["dropped"].get(reason, 0) + 1
            continue
        assert cleaned is not None
        output.append(cleaned)
    stats["output"] = len(output)
    return CleanOutcome(records=output, stats=stats)


def normalize_danmaku_record(
    record: dict[str, Any], pain_dict: PainDict, batch: str | None = None
) -> tuple[dict[str, Any] | None, str | None]:
    bv = str(record.get("bv") or "").strip()
    dm_id = _as_optional_text(record.get("dm_id"))
    if not bv or dm_id is None:
        return None, "missing_key"
    content = normalize_text(record.get("content"))
    if not content:
        return None, "empty_content"
    if is_pure_emoji_or_symbol(content):
        return None, "pure_emoji_symbol"
    if meaningful_length(content) <= SHORT_NOISE_MAX_LEN and not codes_present(content, pain_dict):
        return None, "short_noise"
    return {
        "bv": bv,
        "aid": _as_int(record.get("aid")),
        "batch": batch or str(record.get("batch") or ""),
        "dm_id": dm_id,
        "progress_sec": _as_int(record.get("progress_sec")),
        "content": content,
        "mode": _as_int(record.get("mode"), default=1),
    }, None


def clean_danmaku(
    records: Iterable[dict[str, Any]],
    batch: str,
    pain_dict: PainDict | None = None,
) -> CleanOutcome:
    pd = pain_dict or load_pain_dict()
    raw_list = list(records)
    stats: dict[str, Any] = {
        "input": len(raw_list),
        "duplicates": 0,
        "dropped": {
            "empty_content": 0,
            "pure_emoji_symbol": 0,
            "short_noise": 0,
            "missing_key": 0,
        },
        "output": 0,
    }
    valid: list[dict[str, Any]] = []
    for original_index, record in enumerate(raw_list):
        if not str(record.get("bv") or "").strip() or _as_optional_text(record.get("dm_id")) is None:
            stats["dropped"]["missing_key"] += 1
            continue
        enriched = dict(record)
        enriched["_original_index"] = original_index
        valid.append(enriched)
    unique, kept = _dedupe(
        valid,
        ("bv", "dm_id"),
        lambda idx, rec: (_as_int(rec.get("ctime")), idx),
    )
    stats["duplicates"] = len(valid) - kept
    output: list[dict[str, Any]] = []
    for record in unique:
        cleaned, reason = normalize_danmaku_record(record, pd, batch=batch)
        if reason is not None:
            stats["dropped"][reason] = stats["dropped"].get(reason, 0) + 1
            continue
        assert cleaned is not None
        output.append(cleaned)
    stats["output"] = len(output)
    return CleanOutcome(records=output, stats=stats)
