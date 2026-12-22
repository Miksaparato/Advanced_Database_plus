"""成员A · A1 主评论 + 楼中楼抓取器。"""
from __future__ import annotations

import json

from . import config, schema
from .util import append_jsonl, raw_path


class CommentCrawler:
    def __init__(self, http):
        self.http = http

    def _next_offset(self, cursor: dict):
        """契约：cursor.next 作为 pagination_str.offset；兼容 pagination_reply.next_offset。"""
        pr = cursor.get("pagination_reply") or {}
        if pr.get("next_offset"):
            return pr["next_offset"]
        return cursor.get("next", "")

    def crawl(self, bv: str, aid: int, batch: str, owner_mid, report) -> dict:
        out = raw_path(config.COMMENT_SUBDIR, batch, f"{bv}.jsonl")
        offset = ""
        main_cnt = 0
        sub_cnt = 0
        min_ctime = None
        while True:
            report.incr("main_req")
            params = {
                "oid": aid,
                "type": 1,
                "mode": config.MAIN_REPLY_MODE,
                "pagination_str": json.dumps({"offset": offset}),
            }
            data = self.http.signed_get(config.MAIN_REPLY_URL, params)
            d = data.get("data") or {}
            replies = d.get("replies") or []
            for r in replies:
                rec = schema.build_comment_record(bv, aid, batch, r, "main", owner_mid)
                append_jsonl(out, rec)
                main_cnt += 1
                ctime = rec.get("ctime")
                if ctime and (min_ctime is None or ctime < min_ctime):
                    min_ctime = ctime
                if r.get("rcount", 0) > 0:
                    sub_cnt += self._crawl_subs(out, bv, aid, batch, r, owner_mid, report)
            cursor = d.get("cursor") or {}
            if cursor.get("is_end", True):
                break
            offset = self._next_offset(cursor)
            if offset == "" or offset is None:
                break
        return {"main": main_cnt, "sub": sub_cnt, "min_ctime": min_ctime}

    def _crawl_subs(self, out, bv, aid, batch, root, owner_mid, report) -> int:
        rpid = root.get("rpid")
        pn = 1
        cnt = 0
        while True:
            report.incr("sub_req")
            data = self.http.signed_get(
                config.SUB_REPLY_URL,
                {"oid": aid, "type": 1, "root": rpid, "pn": pn, "ps": config.SUB_REPLY_PS},
            )
            d = data.get("data") or {}
            replies = d.get("replies") or []
            if not replies:
                break
            for r in replies:
                r["root"] = rpid
                rec = schema.build_comment_record(bv, aid, batch, r, "sub", owner_mid)
                append_jsonl(out, rec)
                cnt += 1
            pn += 1
            if len(replies) < config.SUB_REPLY_PS:
                break
        return cnt
