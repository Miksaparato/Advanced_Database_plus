"""成员 B 写给成员 A 的 HBase 写入意图（JSONL 行）。

离线/本地运行无需 HBase：Spark/本地管线把 Put 计划写为 JSONL，A 的加载器
按 ``table + row_key + cells`` 直接写入即可。cells 的 key 为 ``family:qualifier``。
"""

from __future__ import annotations

import json
from typing import Any

from .contracts import LABEL_VERSION, RISK_MODEL_VERSION
from .labeling import LabelResult
from .rowkeys import (
    TABLE_AGG,
    TABLE_COMMENT,
    TABLE_DM,
    TABLE_PAIN_INDEX,
    TABLE_REVIEW,
    agg_rowkey,
    comment_rowkey,
    danmaku_rowkey,
    pain_index_rowkey,
    review_queue_rowkey,
)


def _bool(value: Any) -> str:
    return "true" if bool(value) else "false"


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def plan_line(table: str, row_key: str, cells: dict[str, Any]) -> dict[str, Any]:
    return {
        "table": table,
        "row_key": row_key,
        "cells": {key: str(value) for key, value in cells.items() if value is not None},
    }


def comment_b_cells(record: dict[str, Any]) -> dict[str, str]:
    """t_comment cf_b：爬虫原文/元数据（B 的 job1 负责写）。"""
    cells = {
        "b:content": record["content"],
        "b:like": str(int(record.get("like") or 0)),
        "b:mid_hash": record.get("mid_hash") or "",
        "b:location": record.get("location") or "",
        "b:reply_type": record.get("reply_type") or "main",
        "b:root": record.get("root"),
        "b:parent": record.get("parent"),
        "b:ctime": str(int(record.get("ctime") or 0)),
        "b:is_up_reply": _bool(record.get("is_up_reply")),
        "b:rcount": str(int(record.get("rcount") or 0)),
    }
    return {key: str(value) for key, value in cells.items() if value is not None}


def comment_b_plan(record: dict[str, Any]) -> dict[str, Any]:
    return plan_line(
        TABLE_COMMENT,
        comment_rowkey(record["bv"], record["batch"], record["rpid"]),
        comment_b_cells(record),
    )


def comment_ai_cells(result: LabelResult) -> dict[str, str]:
    """t_comment cf_a：AI 回写列（成员 B 的 job2 负责写）。"""
    return {
        "a:pain_codes": result.pain_codes_csv,
        "a:sentiment": result.sentiment,
        "a:is_ad": _bool(result.is_ad),
        "a:ad_type": result.ad_type or "",
        "a:shill_score": f"{result.shill_score:.4f}",
        "a:risk": f"{result.risk:.3f}",
        "a:conf": f"{result.conf:.3f}",
        "a:evidence": result.evidence_json,
        "a:review_reasons": ",".join(result.review_reasons),
        "a:label_version": LABEL_VERSION,
    }


def comment_ai_plan(record: dict[str, Any], result: LabelResult) -> dict[str, Any]:
    return plan_line(
        TABLE_COMMENT,
        comment_rowkey(record["bv"], record["batch"], record["rpid"]),
        comment_ai_cells(result),
    )


def pain_index_plans(record: dict[str, Any], result: LabelResult) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for code in result.pain_codes:
        excerpt = ""
        for item in result.evidence:
            if item.get("code") == code:
                excerpt = str(item.get("excerpt") or "")
                break
        cells = {
            "i:excerpt": excerpt[:80],
            "i:conf": f"{result.conf:.3f}",
            # i:score 是统计权重（正常 1.0，水军/软广 0.2），严重度权重在 job3 汇总时乘。
            "i:score": f"{result.weight:.1f}",
        }
        rows.append(
            plan_line(
                TABLE_PAIN_INDEX,
                pain_index_rowkey(code, record["bv"], record["batch"], record["rpid"]),
                cells,
            )
        )
    return rows


def review_queue_plan(record: dict[str, Any], result: LabelResult) -> dict[str, Any] | None:
    if not result.review_reasons:
        return None
    cells = {
        "q:content": result.content,
        "q:labels": _json(result.queue_labels()),
        "q:conf": f"{result.conf:.3f}",
        "q:status": "pending",
        "q:reviewer": "",
        "q:bv": record["bv"],
        "q:reasons": ",".join(result.review_reasons),
        "q:label_version": LABEL_VERSION,
    }
    return plan_line(TABLE_REVIEW, review_queue_rowkey(record["batch"], record["rpid"]), cells)


def danmaku_ai_plan(dm: dict[str, Any], label: dict[str, Any]) -> dict[str, Any]:
    return plan_line(
        TABLE_DM,
        danmaku_rowkey(dm["bv"], dm["progress_sec"], dm["dm_id"]),
        {
            "a:pain_codes": label["pain_codes"],
            "a:conf": label["conf"],
            "a:label_version": LABEL_VERSION,
        },
    )


def agg_cells(metrics: dict[str, Any], batch: str, computed_at: str) -> dict[str, str]:
    return {
        "g:risk_score": str(metrics["risk_score"]),
        "g:risk_level": metrics["risk_level"],
        "g:credibility": f"{metrics['credibility']:.3f}",
        "g:conclusion": metrics["conclusion"],
        "g:top_defects": _json(metrics["top_defects"]),
        "g:factors": _json(metrics["factors"]),
        "g:publish_status": "pending_review",
        "g:reviewer": "",
        "g:published_at": "",
        "g:computed_at": computed_at,
        "g:model_version": RISK_MODEL_VERSION,
        "g:batch": batch,
    }


def agg_plan(bv: str, batch: str, metrics: dict[str, Any], computed_at: str) -> dict[str, Any]:
    return plan_line(TABLE_AGG, agg_rowkey(bv, batch), agg_cells(metrics, batch, computed_at))


def agg_trend_plan(bv: str, batch: str, trend: dict[str, Any]) -> dict[str, Any]:
    """job4 只写 trend 列；HBase Put 只更新指定 qualifier，不覆盖 job3 的其它列。"""
    return plan_line(TABLE_AGG, agg_rowkey(bv, batch), {"g:trend": _json(trend)})
