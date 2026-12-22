"""pain_dict.txt 解析与关键词匹配。

词表是唯一事实来源；代码里不写死关键词，避免“词表改了、代码没改”。
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable

from .config_paths import pain_dict_path
from .contracts import PAIN_CODES, tier_weight


@dataclass(frozen=True)
class PainDef:
    code: str
    name: str
    tier: str
    weight: float
    keywords: tuple[str, ...]


@dataclass(frozen=True)
class PainDict:
    items: tuple[PainDef, ...]

    def by_code(self) -> dict[str, PainDef]:
        return {item.code: item for item in self.items}

    def get(self, code: str) -> PainDef:
        for item in self.items:
            if item.code == code:
                return item
        raise KeyError(code)

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(item.code for item in self.items)

    @property
    def names(self) -> dict[str, str]:
        return {item.code: item.name for item in self.items}

    @property
    def weights(self) -> dict[str, float]:
        return {item.code: item.weight for item in self.items}

    @property
    def tiers(self) -> dict[str, str]:
        return {item.code: item.tier for item in self.items}

    def keywords(self) -> dict[str, tuple[str, ...]]:
        return {item.code: item.keywords for item in self.items}


@dataclass(frozen=True)
class KeywordHit:
    code: str
    keyword: str
    start: int
    end: int


class PainDictError(ValueError):
    """词表格式 / 契约错误。"""


def parse_pain_dict(text: str) -> PainDict:
    items: list[PainDef] = []
    seen_codes: set[str] = set()
    seen_keywords: dict[str, str] = {}
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip("\ufeff").rstrip("\r\n")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) == 3:
            parts.append("")  # 允许省略末尾空关键词列（如 OTHER）
        if len(parts) != 4:
            raise PainDictError(
                f"pain_dict.txt:{lineno}: 需要 3~4 个 TAB 分隔字段，实际 {len(parts)} 个"
            )
        code, name, tier, kw_text = (part.strip() for part in parts)
        if code in seen_codes:
            raise PainDictError(f"pain_dict.txt:{lineno}: 重复 pain_code {code}")
        seen_codes.add(code)
        try:
            weight = tier_weight(tier)
        except ValueError as exc:
            raise PainDictError(f"pain_dict.txt:{lineno}: 非法权重档位 {tier!r}") from exc
        keywords = tuple(k.strip() for k in kw_text.split("|") if k.strip())
        for keyword in keywords:
            if keyword in seen_keywords and seen_keywords[keyword] != code:
                raise PainDictError(
                    f"pain_dict.txt:{lineno}: 关键词 {keyword!r} 同时属于 "
                    f"{seen_keywords[keyword]} 与 {code}"
                )
            seen_keywords[keyword] = code
        items.append(PainDef(code=code, name=name, tier=tier, weight=weight, keywords=keywords))

    actual = tuple(item.code for item in items)
    if actual != PAIN_CODES:
        missing = [c for c in PAIN_CODES if c not in actual]
        extra = [c for c in actual if c not in PAIN_CODES]
        raise PainDictError(f"pain_dict 枚举与契约不一致；missing={missing}, extra={extra}")
    return PainDict(items=tuple(items))


@lru_cache(maxsize=8)
def _load_cached(path_str: str, mtime_ns: int, size: int) -> PainDict:
    del mtime_ns, size  # 仅用于缓存失效
    return parse_pain_dict(Path(path_str).read_text(encoding="utf-8"))


def load_pain_dict(path: str | Path | None = None) -> PainDict:
    target = Path(path) if path is not None else pain_dict_path()
    stat = target.stat()
    return _load_cached(str(target.resolve()), stat.st_mtime_ns, stat.st_size)


def find_keyword_hits(text: str, pain_dict: PainDict) -> list[KeywordHit]:
    """找出全部最长的、互不重叠的关键词命中（尚未判定否定/情感）。

    规则：按 ``(start, -length)`` 贪心，某个位置优先最长关键词，并跳过与之重叠的命中。
    同一位置不同 code 的重叠由最长关键词决定；同长度时按词表顺序。
    """
    if not text:
        return []
    candidates: list[tuple[int, int, int, str, str]] = []
    order = {item.code: idx for idx, item in enumerate(pain_dict.items)}
    for item in pain_dict.items:
        for keyword in item.keywords:
            start = 0
            while True:
                idx = text.find(keyword, start)
                if idx < 0:
                    break
                candidates.append((idx, idx + len(keyword), order[item.code], item.code, keyword))
                start = idx + 1
    candidates.sort(key=lambda c: (c[0], -(c[1] - c[0]), c[2]))
    selected: list[KeywordHit] = []
    cursor = -1
    for start, end, _order, code, keyword in candidates:
        if start < cursor:
            continue
        selected.append(KeywordHit(code=code, keyword=keyword, start=start, end=end))
        cursor = end
    return selected


def codes_present(text: str, pain_dict: PainDict) -> set[str]:
    """清洗阶段判断“是否命中任意痛点词”（不管否定/情感），用于 ≤4 字规则。"""
    return {hit.code for hit in find_keyword_hits(text, pain_dict)}


def keyword_index(pain_dict: PainDict) -> dict[str, Iterable[str]]:
    """调试/文档友好：pain_code -> 关键词列表。"""
    return {item.code: item.keywords for item in pain_dict.items}
