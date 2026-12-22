"""成员A · 输出 schema（与开发文档 4.4 / 交接文档 §2 逐字段对齐）。

raw/comment/{batch}/{bv}.jsonl ：
{"bv","aid","batch","rpid","parent","root","reply_type","mid_hash","ctime",
 "like","content","location","rcount","is_up_reply"}

raw/danmaku/{batch}/{bv}.jsonl ：
{"bv","aid","batch","dm_id","progress_sec","content","mode"}

raw/bv_meta/{batch}.jsonl ：
{"bv","aid","title","desc","pubdate","duration","reply_total","seed_type",
 "owner_mid_hash"}   # owner_mid_hash 为建议新增可选字段（供 P1 展示「UP主（脱敏）」）
"""
from __future__ import annotations

from . import config
from .util import extract_province, hash_mid


def build_meta_record(bv: str, meta: dict, seed_type: str) -> dict:
    """从 view 接口 data 构造视频元数据记录。"""
    owner_mid = (meta.get("owner") or {}).get("mid")
    return {
        "bv": bv,
        "aid": meta.get("aid"),
        "title": (meta.get("title") or "").strip(),
        "desc": (meta.get("desc") or "").strip(),
        "pubdate": meta.get("pubdate"),
        "duration": meta.get("duration"),
        "reply_total": (meta.get("stat") or {}).get("reply"),  # 仅作覆盖率分母，不外显
        "seed_type": config.normalize_seed_type(seed_type),
        "owner_mid_hash": hash_mid(owner_mid) if owner_mid is not None else "",
    }


def _norm_ref(value):
    """B 站主评论的 parent/root 常为 0，归一化为 null，与 sample_data 约定一致。"""
    return value if value not in (None, "", 0, "0") else None


def build_comment_record(bv: str, aid: int, batch: str, reply: dict,
                         reply_type: str, owner_mid) -> dict:
    """构造主评论 / 楼中楼记录。is_up_reply 依据：评论作者 mid == 视频 UP 主 mid。"""
    member = reply.get("member") or {}
    return {
        "bv": bv,
        "aid": aid,
        "batch": batch,
        "rpid": reply.get("rpid"),
        "parent": _norm_ref(reply.get("parent")),
        "root": _norm_ref(reply.get("root")),
        "reply_type": reply_type,
        "mid_hash": hash_mid(member.get("mid")),
        "ctime": reply.get("ctime"),
        "like": reply.get("like"),
        "content": ((reply.get("content") or {}).get("message") or "").strip(),
        "location": extract_province(
            (reply.get("reply_control") or {}).get("location") or reply.get("location")
        ),
        "rcount": reply.get("rcount", 0),
        "is_up_reply": bool(owner_mid is not None and member.get("mid") == owner_mid),
    }


def build_dm_record(bv: str, aid: int, batch: str, elem: dict) -> dict:
    """构造弹幕记录。progress_sec 由毫秒换算为秒（向下取整）。"""
    progress_ms = int(elem.get("progress", 0))
    return {
        "bv": bv,
        "aid": aid,
        "batch": batch,
        "dm_id": elem.get("id"),
        "progress_sec": progress_ms // 1000,
        "content": elem.get("content", ""),
        "mode": elem.get("mode"),
    }
