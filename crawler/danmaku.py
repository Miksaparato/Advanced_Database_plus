"""成员A · A2 弹幕抓取：seg.so 分段全抓 + protobuf 解析 + 落盘。"""
from __future__ import annotations

import math

from . import config, dm_pb, schema
from .util import append_jsonl, raw_path


class DanmakuCrawler:
    def __init__(self, http):
        self.http = http

    def crawl(self, bv: str, aid: int, batch: str, duration: int, report) -> int:
        out = raw_path(config.DANMAKU_SUBDIR, batch, f"{bv}.jsonl")
        seg_count = max(1, math.ceil(int(duration or 0) / config.DM_SEG_SECONDS))
        total = 0
        for idx in range(1, seg_count + 1):
            report.incr("dm_seg_req")
            try:
                raw = self.http.get_bytes(
                    config.DM_SEG_URL,
                    {"type": 1, "oid": aid, "segment_index": idx},
                )
                elems = dm_pb.parse_dm_seg(raw)
            except Exception as e:
                report.incr("dm_seg_fail")
                report.note(f"弹幕分段 {idx} 失败：{e}")
                continue
            for elem in elems:
                rec = schema.build_dm_record(bv, aid, batch, elem)
                append_jsonl(out, rec)
                total += 1
            report.incr("dm_seg_ok")
        return total
