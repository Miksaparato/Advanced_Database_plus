"""统一出口脱敏：mid_hash 只允许截取末 4 位展示，明文 mid/昵称/城市绝不进入响应。

mid 明文在爬虫阶段就已哈希、昵称未采集，因此后端不会接触明文；
这里再做一次白名单式构造 + 出口敏感键审计，防止 HBase 适配器或未来改动误泄 mid_hash。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

#: 响应里绝不允许出现的精确键名（避免 mid_hash 全量外泄/昵称/城市出现）。
FORBIDDEN_EXPORT_KEYS = frozenset(
    {
        "mid",
        "mid_hash",
        "midHash",
        "owner_mid_hash",
        "owner_mid",
        "nickname",
        "uname",
        "user_name",
        "username",
        "location",
        "ip",
        "ip_location",
        "city",
        "province",
        "sex",
        "face",
        "sign",
        "raw_content",
        "raw",
    }
)


def mask_user(mid_hash: object) -> str:
    """例：``用户**7f3a``。只暴露哈希末 4 位，绝不返回完整 mid_hash。"""
    text = str(mid_hash or "").strip().lower()
    if len(text) >= 4:
        suffix = text[-4:]
    else:
        suffix = hashlib.sha256(text.encode("utf-8")).hexdigest()[-4:]
    return f"用户**{suffix}"


def mask_up(owner_mid_hash: object) -> str | None:
    text = str(owner_mid_hash or "").strip().lower()
    if not text:
        return None
    suffix = text[-4:] if len(text) >= 4 else hashlib.sha256(text.encode("utf-8")).hexdigest()[-4:]
    return f"UP主**{suffix}"


def find_forbidden_keys(payload: Any, path: str = "$") -> list[str]:
    """递归查找响应中是否出现不允许的键名；返回 ``路径.键`` 列表。"""
    hits: list[str] = []
    if isinstance(payload, Mapping):
        for key, value in payload.items():
            child = f"{path}.{key}"
            if str(key) in FORBIDDEN_EXPORT_KEYS:
                hits.append(child)
            hits.extend(find_forbidden_keys(value, child))
    elif isinstance(payload, (list, tuple)):
        for index, item in enumerate(payload):
            hits.extend(find_forbidden_keys(item, f"{path}[{index}]"))
    return hits


def serialize_for_audit(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def assert_export_safe(payload: Any, *, forbidden_values: tuple[str, ...] = ()) -> None:
    """供测试/合规脚本使用：既查键名，也查是否把某个完整 mid_hash 原样带出。"""
    keys = find_forbidden_keys(payload)
    if keys:
        raise AssertionError(f"forbidden export keys: {keys[:5]}")
    text = serialize_for_audit(payload)
    for value in forbidden_values:
        if value and value in text:
            raise AssertionError("full mid_hash value leaked in exported payload")
