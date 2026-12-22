"""水军识别 v1：simhash 模板文案 + 单日刷屏 + 跨视频复用 + 5 分钟爆发。

公式（项目文档 6.3）：shill_score = 0.4·norm(f1) + 0.3·f2 + 0.2·f3 + 0.1·norm(f4)
归一化（v1 固化，写入 spark/README.md）：
  norm(f1) = min(1, 单日最高发评数 / 20)
  f2 = 该用户与“其他用户”simhash 距离 ≤3 的评论占比
  f3 = 该用户同文案跨 bv 复用的评论占比
  norm(f4) = min(1, 任意 5 分钟窗口最高发评数 / 10)
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .contracts import (
    BATCH_TIMEZONE,
    SHILL_F1_FULL_COUNT,
    SHILL_F4_FULL_COUNT,
    SHILL_SUSPECT_THRESHOLD,
    SHILL_THRESHOLD,
    SHILL_WINDOW_SECONDS,
)
from .textnorm import normalize_for_simhash

_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]|[a-z0-9]+")
try:
    _TZ = ZoneInfo(BATCH_TIMEZONE)
except ZoneInfoNotFoundError:  # Windows 精简环境/未安装 tzdata 时，中国无夏令时，固定 UTC+8 等价
    _TZ = timezone(timedelta(hours=8))
_MASK64 = (1 << 64) - 1


def tokenize_for_simhash(text: str) -> list[str]:
    return _TOKEN_RE.findall(normalize_for_simhash(text).lower())


def simhash64(text: str) -> int:
    tokens = tokenize_for_simhash(text)
    if not tokens:
        return 0
    counts: dict[str, int] = defaultdict(int)
    for token in tokens:
        counts[token] += 1
    vector = [0] * 64
    for token, count in counts.items():
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest, "big")
        for bit in range(64):
            if (h >> bit) & 1:
                vector[bit] += count
            else:
                vector[bit] -= count
    result = 0
    for bit in range(64):
        if vector[bit] > 0:
            result |= 1 << bit
    return result & _MASK64


def hamming64(a: int, b: int) -> int:
    return ((a ^ b) & _MASK64).bit_count()


def simhash_bands(value: int) -> tuple[int, int, int, int]:
    """4 个 16-bit band；汉明距离 ≤3 的两条 simhash 必有一个 band 相同。"""
    return tuple((value >> (16 * i)) & 0xFFFF for i in range(4))  # type: ignore[return-value]


def normalize_shill_features(max_daily: int, f2: float, f3: float, max_5min: int) -> dict[str, float]:
    f1_norm = min(1.0, max(0, max_daily) / SHILL_F1_FULL_COUNT)
    f4_norm = min(1.0, max(0, max_5min) / SHILL_F4_FULL_COUNT)
    f2_clamped = min(1.0, max(0.0, float(f2)))
    f3_clamped = min(1.0, max(0.0, float(f3)))
    score = 0.4 * f1_norm + 0.3 * f2_clamped + 0.2 * f3_clamped + 0.1 * f4_norm
    return {
        "f1": round(f1_norm, 4),
        "f2": round(f2_clamped, 4),
        "f3": round(f3_clamped, 4),
        "f4": round(f4_norm, 4),
        "shill_score": round(score, 4),
    }


def _day_of(ctime: int) -> str:
    return datetime.fromtimestamp(int(ctime), tz=_TZ).strftime("%Y-%m-%d")


def _max_in_window(timestamps: Iterable[int], window: int = SHILL_WINDOW_SECONDS) -> int:
    times = sorted(int(t) for t in timestamps)
    best = 0
    left = 0
    for right, current in enumerate(times):
        while current - times[left] > window:
            left += 1
        best = max(best, right - left + 1)
    return best


def compute_user_shill_features(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """纯 Python 参考实现，供本地演示管线、单测与后端 demo 复用。

    ``records`` 需是同一批次去重后的评论（含 mid_hash / bv / content / ctime）。
    """
    by_user: dict[str, list[dict[str, Any]]] = defaultdict(list)
    hashes: dict[int, int] = {}
    for idx, rec in enumerate(records):
        by_user[str(rec["mid_hash"])].append(rec)
        hashes[idx] = simhash64(str(rec.get("content", "")))

    # band -> [(user, hash)]，只需按 band 查候选再验证汉明距离。
    band_index: dict[tuple[int, int], list[tuple[str, int]]] = defaultdict(list)
    for idx, rec in enumerate(records):
        user = str(rec["mid_hash"])
        h = hashes[idx]
        for band_no, band in enumerate(simhash_bands(h)):
            band_index[(band_no, band)].append((user, h))

    near_matched: dict[int, bool] = {}
    for idx, rec in enumerate(records):
        user = str(rec["mid_hash"])
        h = hashes[idx]
        found = False
        seen: set[int] = set()
        for band_no, band in enumerate(simhash_bands(h)):
            for other_user, other_hash in band_index[(band_no, band)]:
                if other_user == user:
                    continue
                if other_hash in seen:
                    continue
                seen.add(other_hash)
                if hamming64(h, other_hash) <= 3:
                    found = True
                    break
            if found:
                break
        near_matched[idx] = found

    # f3：同用户同文案跨 bv。
    user_content_bvs: dict[tuple[str, str], set[str]] = defaultdict(set)
    for rec in records:
        user = str(rec["mid_hash"])
        user_content_bvs[(user, str(rec.get("content", "")))].add(str(rec.get("bv", "")))
    cross_bv: dict[int, bool] = {}
    for idx, rec in enumerate(records):
        user = str(rec["mid_hash"])
        key = (user, str(rec.get("content", "")))
        cross_bv[idx] = len(user_content_bvs[key]) >= 2

    index_by_user: dict[str, list[int]] = defaultdict(list)
    for idx, rec in enumerate(records):
        index_by_user[str(rec["mid_hash"])].append(idx)

    result: dict[str, dict[str, Any]] = {}
    for user, indices in by_user.items():
        items = list(indices)
        day_counts: dict[str, int] = defaultdict(int)
        for rec in items:
            day_counts[_day_of(rec["ctime"])] += 1
        max_daily = max(day_counts.values()) if day_counts else 0
        idxs = index_by_user[user]
        f2 = sum(1 for i in idxs if near_matched[i]) / len(idxs) if idxs else 0.0
        f3 = sum(1 for i in idxs if cross_bv[i]) / len(idxs) if idxs else 0.0
        max_5min = _max_in_window((int(rec["ctime"]) for rec in items))
        feats = normalize_shill_features(max_daily, f2, f3, max_5min)
        score = feats["shill_score"]
        result[user] = {
            "total_comments": len(items),
            "max_daily": max_daily,
            "max_5min": max_5min,
            "f1": feats["f1"],
            "f2": feats["f2"],
            "f3": feats["f3"],
            "f4": feats["f4"],
            "shill_score": score,
            "shill_flag": score >= SHILL_THRESHOLD,
            "shill_suspect": SHILL_SUSPECT_THRESHOLD <= score < SHILL_THRESHOLD,
        }
    return result


def is_shill_score(score: float) -> bool:
    return score >= SHILL_THRESHOLD


def is_shill_suspect_score(score: float) -> bool:
    return SHILL_SUSPECT_THRESHOLD <= score < SHILL_THRESHOLD
