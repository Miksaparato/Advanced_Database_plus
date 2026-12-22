"""HBase RowKey 的唯一实现（Python 版）。Java 侧必须用同一公式，见交接文档。

* salt 为两位小写十六进制：``md5((bv + str(rpid)).encode("utf-8"))`` 的首字节低 4 位。
  用 MD5 而不是列语言各自的 hashCode，是为了跨语言可重复。
* t_dm 的 progress 固定为 10 位十进制零填充（例如 ``0000000123``），保证字典序==时间序。
"""

from __future__ import annotations

import hashlib
from typing import Any

TABLE_COMMENT = "ns_stone:t_comment"
TABLE_DM = "ns_stone:t_dm"
TABLE_PAIN_INDEX = "ns_stone:t_pain_index"
TABLE_AGG = "ns_stone:t_agg"
TABLE_REVIEW = "ns_stone:t_review_queue"
TABLE_BV_META = "ns_stone:t_bv_meta"


def _as_text(value: Any) -> str:
    return str(value)


def salt_hex(bv: str, ident: Any, modulus: int = 16) -> str:
    """行级 salt：两位小写十六进制，0..15。"""
    key = f"{bv}{_as_text(ident)}".encode("utf-8")
    digest = hashlib.md5(key).digest()  # noqa: S324 - 仅用于打散分片，不用于安全
    return f"{digest[0] % modulus:02x}"


def comment_rowkey(bv: str, batch: str, rpid: Any) -> str:
    return f"{salt_hex(bv, rpid)}|{bv}|{batch}|{_as_text(rpid)}"


def danmaku_rowkey(bv: str, progress_sec: Any, dm_id: Any) -> str:
    progress = f"{int(progress_sec):010d}"
    return f"{salt_hex(bv, dm_id)}|{bv}|{progress}|{_as_text(dm_id)}"


def pain_index_rowkey(pain_code: str, bv: str, batch: str, rpid: Any) -> str:
    return f"{pain_code}|{salt_hex(bv, rpid)}|{bv}|{batch}|{_as_text(rpid)}"


def agg_rowkey(bv: str, batch: str) -> str:
    return f"{bv}|{batch}"


def review_queue_rowkey(batch: str, rpid: Any) -> str:
    return f"{batch}|{_as_text(rpid)}"


def parse_comment_rowkey(key: str) -> dict[str, str]:
    """解析 ``salt|bv|batch|rpid``；返回 dict，便于适配器测试。"""
    parts = key.split("|")
    if len(parts) != 4:
        raise ValueError(f"invalid t_comment rowkey: {key!r}")
    salt, bv, batch, rpid = parts
    return {"salt": salt, "bv": bv, "batch": batch, "rpid": rpid}


def parse_pain_index_rowkey(key: str) -> dict[str, str]:
    parts = key.split("|")
    if len(parts) != 5:
        raise ValueError(f"invalid t_pain_index rowkey: {key!r}")
    code, salt, bv, batch, rpid = parts
    return {"pain_code": code, "salt": salt, "bv": bv, "batch": batch, "rpid": rpid}


def parse_danmaku_rowkey(key: str) -> dict[str, str]:
    parts = key.split("|")
    if len(parts) != 4:
        raise ValueError(f"invalid t_dm rowkey: {key!r}")
    salt, bv, progress, dm_id = parts
    return {"salt": salt, "bv": bv, "progress": progress, "dm_id": dm_id}


def parse_agg_rowkey(key: str) -> dict[str, str]:
    parts = key.split("|")
    if len(parts) != 2:
        raise ValueError(f"invalid t_agg rowkey: {key!r}")
    bv, batch = parts
    return {"bv": bv, "batch": batch}
