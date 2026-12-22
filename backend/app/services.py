"""业务服务层：报告、证据链、机型聚合、避坑指南、复核与发布（成员 C）。

所有对外字段在这里做白名单式构造并统一脱敏；不在响应中放 mid_hash/昵称/城市。
"""
from __future__ import annotations

import base64
import json
import re
from collections import defaultdict
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo
from uuid import uuid4

from stone_core.contracts import (
    AFTERSALE_CODES,
    AI_DISCLAIMER,
    BATCH_TIMEZONE,
    CREDIBILITY_WARN_THRESHOLD,
    PAIN_CODE_SET,
    RISK_LEVEL_LABELS,
    RISK_LEVEL_HINTS,
    RISK_MODEL_VERSION,
    SEED_TYPE_LABELS,
    SEED_TYPES,
    risk_level_for,
    risk_level_key_for,
)
from stone_core.labeling import make_excerpt, normalize_pain_codes
from stone_core.pain_dict import find_keyword_hits, load_pain_dict
from stone_core.scoring import (
    SEVERITY_HIGH_RATIO,
    SEVERITY_MID_RATIO,
    combine_factors,
    compute_metrics,
    compute_trend,
    credibility_from_factors,
    risk_score_from_factors,
)

from .errors import ApiError, ConflictError, NotFoundError, ServiceUnavailableError, ValidationError
from .masking import mask_up, mask_user

BATCH_RE = re.compile(r"^\d{8}$")
BVID_RE = re.compile(r"^BV1[0-9A-Za-z]{9}$")
_TZ = ZoneInfo(BATCH_TIMEZONE)
MAX_TRIGGERS = 200
MAX_AUDIT = 5000


# --------------------------------------------------------------------------- helpers
def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _require_video(repo, bv: str) -> dict[str, Any]:
    if not bv or not isinstance(bv, str):
        raise ValidationError("bv 不能为空", code="invalid_bv")
    video = repo.get_video(bv)
    if video is None:
        raise NotFoundError(f"视频不存在：{bv}")
    return video


def _validate_batch(batch: str | None) -> None:
    if batch is not None and not BATCH_RE.fullmatch(batch):
        raise ValidationError(f"batch 需为 yyyyMMdd：{batch!r}", code="invalid_batch")


def _validate_seed_type(seed_type: str | None) -> None:
    if seed_type is not None and seed_type not in SEED_TYPES:
        raise ValidationError(f"seed_type 必须是 {', '.join(SEED_TYPES)} 之一", code="invalid_seed_type")


def _validate_pain_code(code: str) -> None:
    if code not in PAIN_CODE_SET:
        raise ValidationError(f"未知 pain_code：{code}", code="invalid_pain_code")


def _date_from_ctime(ctime: Any) -> str:
    try:
        return datetime.fromtimestamp(int(ctime or 0), tz=_TZ).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _parse_evidence(comment: dict[str, Any]) -> list[dict[str, Any]]:
    value = comment.get("evidence")
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return [item for item in parsed if isinstance(item, dict)] if isinstance(parsed, list) else []
        except (TypeError, ValueError):
            return []
    return []


def _spans_for(comment: dict[str, Any], pain_code: str) -> list[dict[str, Any]]:
    content = str(comment.get("content") or "")
    spans: list[dict[str, Any]] = []
    for item in _parse_evidence(comment):
        if item.get("code") != pain_code:
            continue
        try:
            start, end = int(item.get("start")), int(item.get("end"))
        except (TypeError, ValueError):
            continue
        if 0 <= start < end <= len(content):
            spans.append({"start": start, "end": end, "text": content[start:end]})
    # 去重并保持原顺序
    seen: set[tuple[int, int]] = set()
    unique: list[dict[str, Any]] = []
    for span in spans:
        key = (span["start"], span["end"])
        if key not in seen:
            seen.add(key)
            unique.append(span)
    return unique


def _comment_codes(comment: dict[str, Any]) -> list[str]:
    return list(normalize_pain_codes(comment.get("pain_codes")))


def _comment_evidence_excerpt(comment: dict[str, Any], pain_code: str) -> str:
    for item in _parse_evidence(comment):
        if item.get("code") == pain_code and item.get("excerpt"):
            return str(item["excerpt"])[:80]
    return str(comment.get("content") or "")[:80]


def _sub_replies(comments: list[dict[str, Any]], main_rpid: str) -> list[dict[str, Any]]:
    subs: list[dict[str, Any]] = []
    for comment in comments:
        if str(comment.get("reply_type") or "main") != "sub":
            continue
        root = comment.get("root")
        parent = comment.get("parent")
        if str(root) == main_rpid or str(parent) == main_rpid:
            subs.append(comment)
    subs.sort(key=lambda c: (int(c.get("ctime") or 0), str(c.get("rpid"))))
    return subs


def _latest_published(aggs: list[dict[str, Any]]) -> dict[str, Any] | None:
    published = [a for a in aggs if a.get("publish_status") == "published"]
    if not published:
        return None
    return max(published, key=lambda a: str(a.get("batch") or ""))


def _select_aggregate(repo, bv: str, batch_param: str | None) -> dict[str, Any]:
    aggs = repo.list_aggregates(bv)
    if not aggs:
        raise NotFoundError(f"视频 {bv} 暂无研判批次")
    if batch_param in (None, "", "latest"):
        published = [a for a in aggs if a.get("publish_status") == "published"]
        return max(published or aggs, key=lambda a: str(a.get("batch") or ""))
    _validate_batch(batch_param)
    chosen = next((a for a in aggs if str(a.get("batch")) == batch_param), None)
    if chosen is None:
        raise NotFoundError(f"未找到批次 {batch_param} 的研判结果")
    return chosen


def _public_agg(repo, video: dict[str, Any], agg: dict[str, Any]) -> dict[str, Any]:
    bv = str(video.get("bv") or agg.get("bv"))
    published = agg.get("publish_status") == "published"
    score = int(agg.get("risk_score") or 0)
    credibility = float(agg.get("credibility") or 0.0)
    level_key = risk_level_key_for(score)
    defects_out: list[dict[str, Any]] = []
    for d in agg.get("top_defects") or []:
        defects_out.append(
            {
                "pain_code": d.get("pain_code"),
                "name": d.get("name"),
                "mention": int(d.get("mention") or 0),
                "mention_weighted": float(d.get("mention_weighted", d.get("mention") or 0)),
                "rate": float(d.get("rate") or 0.0),
                "weight_tier": d.get("weight_tier"),
                "weight": d.get("weight"),
                "severity": d.get("severity"),
                "severity_key": d.get("severity_key"),
                "excerpt": d.get("excerpt") or "",
            }
        )
    factors = agg.get("factors") or {}
    return {
        "bv": bv,
        "title": video.get("title", ""),
        "seed_type": video.get("seed_type"),
        "seed_type_label": SEED_TYPE_LABELS.get(str(video.get("seed_type")), str(video.get("seed_type") or "")),
        "pubdate": video.get("pubdate"),
        "duration": video.get("duration"),
        "up": mask_up(video.get("owner_mid_hash")),
        "batch": str(agg.get("batch")),
        "publish_status": agg.get("publish_status") or "pending_review",
        "published": published,
        "risk_score": score,
        "risk_level": agg.get("risk_level") or risk_level_for(score),
        "risk_level_key": level_key,
        "risk_level_hint": RISK_LEVEL_HINTS.get(level_key, ""),
        "credibility": round(credibility, 3),
        "sample_insufficient": credibility < CREDIBILITY_WARN_THRESHOLD,
        "valid_n": int(factors.get("valid_n", 0)),
        "total_n": int(factors.get("total", 0)),
        # 红线：conclusion / trend 仅在组长发布后对前端可见。
        "conclusion": agg.get("conclusion") if published else None,
        "defects": defects_out,
        "trend": (agg.get("trend") or {}) if published else {},
        "computed_at": agg.get("computed_at"),
        "published_at": agg.get("published_at") if published else None,
        "model_version": agg.get("model_version") or RISK_MODEL_VERSION,
        "ai_footer": AI_DISCLAIMER,
    }


# --------------------------------------------------------------------------- videos
def list_videos(repo, seed_type: str | None = None) -> dict[str, Any]:
    _validate_seed_type(seed_type)
    aggs_by_bv: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for agg in repo.list_aggregates():
        aggs_by_bv[str(agg.get("bv"))].append(agg)
    items: list[dict[str, Any]] = []
    for video in repo.list_videos():
        bv = str(video.get("bv"))
        if seed_type and video.get("seed_type") != seed_type:
            continue
        aggs = sorted(aggs_by_bv.get(bv, []), key=lambda a: str(a.get("batch") or ""))
        latest_agg = aggs[-1] if aggs else None
        pub = _latest_published(aggs)
        score = int(pub.get("risk_score")) if pub else None
        items.append(
            {
                "bv": bv,
                "aid": video.get("aid"),
                "title": video.get("title", ""),
                "seed_type": video.get("seed_type"),
                "seed_type_label": SEED_TYPE_LABELS.get(str(video.get("seed_type")), str(video.get("seed_type") or "")),
                "pubdate": video.get("pubdate"),
                "duration": video.get("duration"),
                "latest_batch": str(latest_agg.get("batch")) if latest_agg else None,
                "published_batch": str(pub.get("batch")) if pub else None,
                "pending_review": bool(latest_agg is not None and latest_agg.get("publish_status") != "published"),
                "risk_score": score,
                "risk_level": (pub.get("risk_level") or risk_level_for(score)) if pub else None,
                "risk_level_key": risk_level_key_for(score) if pub else None,
                "credibility": float(pub.get("credibility") or 0.0) if pub else None,
                "published": pub is not None,
            }
        )
    items.sort(key=lambda it: (it["risk_score"] is None, -(it["risk_score"] or 0), it["bv"]))
    return {"items": items, "total": len(items)}


# --------------------------------------------------------------------------- report
def get_report(repo, bv: str, batch_param: str | None = None) -> dict[str, Any]:
    video = _require_video(repo, bv)
    agg = _select_aggregate(repo, bv, batch_param)
    return _public_agg(repo, video, agg)


# --------------------------------------------------------------------------- evidence
def _encode_cursor(ctime: int, rpid: str) -> str:
    raw = json.dumps({"c": int(ctime), "r": rpid}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str) -> tuple[int, str]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        return int(payload["c"]), str(payload["r"])
    except Exception as exc:  # noqa: BLE001
        raise ValidationError("cursor 无效", code="invalid_cursor") from exc


def get_evidence(
    repo,
    pain_code: str,
    bv: str,
    batch_param: str | None = None,
    cursor: str | None = None,
    limit: int = 10,
    max_limit: int = 50,
) -> dict[str, Any]:
    _validate_pain_code(pain_code)
    if limit < 1 or limit > max_limit:
        raise ValidationError(f"limit 需在 1~{max_limit} 之间", code="invalid_limit")
    _require_video(repo, bv)
    agg = _select_aggregate(repo, bv, batch_param)
    batch = str(agg.get("batch"))
    comments = repo.list_comments(bv, batch)
    index_rows = repo.list_pain_index(pain_code, bv, batch)
    index_by_rpid: dict[str, dict[str, Any]] = {}
    for row in index_rows:
        index_by_rpid.setdefault(str(row.get("rpid")), row)

    candidates: list[dict[str, Any]] = []
    for comment in comments:
        if pain_code in _comment_codes(comment):
            candidates.append(comment)
    candidates.sort(key=lambda c: (int(c.get("ctime") or 0), str(c.get("rpid"))), reverse=True)
    total = len(candidates)
    if cursor:
        last_ctime, last_rpid = _decode_cursor(cursor)
        candidates = [
            c for c in candidates if (int(c.get("ctime") or 0), str(c.get("rpid"))) < (last_ctime, last_rpid)
        ]
    page = candidates[:limit]
    has_more = len(candidates) > limit
    next_cursor = _encode_cursor(int(page[-1].get("ctime") or 0), str(page[-1].get("rpid"))) if has_more and page else None

    items: list[dict[str, Any]] = []
    for comment in page:
        rpid = str(comment.get("rpid"))
        idx = index_by_rpid.get(rpid, {})
        spans = _spans_for(comment, pain_code)
        highlight = _comment_evidence_excerpt(comment, pain_code)
        if not highlight:
            highlight = str(idx.get("excerpt") or "")[:80]
        subs = []
        for sub in _sub_replies(comments, rpid):
            subs.append(
                {
                    "rpid": str(sub.get("rpid")),
                    "user": mask_user(sub.get("mid_hash")),
                    "date": _date_from_ctime(sub.get("ctime")),
                    "content": sub.get("content", ""),
                    "like": int(sub.get("like") or 0),
                    "pain_codes": _comment_codes(sub),
                    "conf": float(sub.get("conf") or 0.0),
                    "is_up_reply": bool(sub.get("is_up_reply")),
                }
            )
        weight = float(comment.get("weight", 1.0 if not comment.get("invalid") else 0.2))
        items.append(
            {
                "rpid": rpid,
                "user": mask_user(comment.get("mid_hash")),
                "date": _date_from_ctime(comment.get("ctime")),
                "ctime": int(comment.get("ctime") or 0),
                "content": comment.get("content", ""),
                "highlight": highlight,
                "spans": spans,
                "pain_codes": _comment_codes(comment),
                "conf": float(comment.get("conf") or 0.0),
                "weight": weight,
                "low_weight": weight < 1.0,
                "like": int(comment.get("like") or 0),
                "reply_type": comment.get("reply_type") or "main",
                "is_up_reply": bool(comment.get("is_up_reply")),
                "sub_replies": subs,
            }
        )
    return {
        "pain_code": pain_code,
        "bv": bv,
        "batch": batch,
        "list": items,
        "total": total,
        "limit": limit,
        "next_cursor": next_cursor,
    }


# --------------------------------------------------------------------------- machines
def _severity_from_ratio(raw: float, max_raw: float) -> tuple[str, str]:
    ratio = raw / max_raw if max_raw > 0 else 0.0
    if ratio >= SEVERITY_HIGH_RATIO:
        return "高", "high"
    if ratio >= SEVERITY_MID_RATIO:
        return "中", "mid"
    return "低", "low"


def list_machines(repo) -> dict[str, Any]:
    mapping = repo.list_machine_map()
    videos = {str(v.get("bv")): v for v in repo.list_videos()}
    aggs_by_bv: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for agg in repo.list_aggregates():
        aggs_by_bv[str(agg.get("bv"))].append(agg)
    published: dict[str, dict[str, Any]] = {}
    for bv in mapping:
        pub = _latest_published(aggs_by_bv.get(bv, []))
        if pub:
            published[bv] = pub

    grouped: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for bv, machine in mapping.items():
        machine_name = str(machine or "").strip()
        if not machine_name or bv not in published:
            continue
        grouped[machine_name].append((bv, published[bv]))

    pd = load_pain_dict()
    items: list[dict[str, Any]] = []
    for machine, pairs in grouped.items():
        agg_list = [agg for _bv, agg in pairs]
        factors_list = [agg.get("factors") for agg in agg_list]
        if any(not isinstance(f, dict) for f in factors_list):
            raise ServiceUnavailableError(
                "t_agg 缺少 g:factors 列，无法做机型级口径合并；请按交接文档补全 factors 后重算。"
            )
        combined = combine_factors(factors_list)  # type: ignore[arg-type]
        score, level, key = risk_score_from_factors(combined)
        credibility = credibility_from_factors(combined)
        mention_by_code: dict[str, float] = defaultdict(float)
        for agg in agg_list:
            for d in agg.get("top_defects") or []:
                code = str(d.get("pain_code"))
                mention_by_code[code] += float(d.get("mention_weighted", d.get("mention") or 0))
        rows: list[tuple[str, float, float]] = []
        for code, weighted in mention_by_code.items():
            if weighted <= 0 or code not in pd.codes:
                continue
            pdef = pd.get(code)
            rows.append((code, weighted, weighted * pdef.weight))
        rows.sort(key=lambda r: -r[2])
        max_raw = rows[0][2] if rows else 0.0
        defects = []
        for code, weighted, raw in rows:
            pdef = pd.get(code)
            severity, severity_key = _severity_from_ratio(raw, max_raw)
            defects.append(
                {
                    "pain_code": code,
                    "name": pdef.name,
                    "mention": int(round(weighted)),
                    "mention_weighted": round(weighted, 4),
                    "rate": round(weighted / combined["valid_n"], 4) if combined.get("valid_n") else 0.0,
                    "weight_tier": pdef.tier,
                    "severity": severity,
                    "severity_key": severity_key,
                }
            )
        aff = [d for d in defects if d["pain_code"] in AFTERSALE_CODES]
        if combined.get("aftersale_weighted", 0) > 0 and aff:
            names = "、".join(d["name"] for d in aff[:2])
            summary = f"售后类加权提及密度 {combined.get('aftersale_ratio', 0) * 100:.1f}%，主要涉及{names}。"
        else:
            summary = "售后类负面提及较少。"
        items.append(
            {
                "machine": machine,
                "video_count": len(pairs),
                "bv_list": sorted(bv for bv, _agg in pairs),
                "risk_score": score,
                "risk_level": level,
                "risk_level_key": key,
                "risk_level_hint": RISK_LEVEL_HINTS.get(key, ""),
                "credibility": credibility,
                "sample_insufficient": credibility < CREDIBILITY_WARN_THRESHOLD,
                "top_defects": defects[:3],
                "defect_count": len(defects),
                "after_sale_summary": summary,
                "valid_n": int(combined.get("valid_n", 0)),
                "total_n": int(combined.get("total", 0)),
            }
        )
    items.sort(key=lambda it: (-int(it["risk_score"]), str(it["machine"])))
    return {"items": items, "total": len(items)}


# --------------------------------------------------------------------------- guide
def _guide_items(doc: Any) -> list[dict[str, Any]]:
    if isinstance(doc, dict):
        items = doc.get("items")
        if isinstance(items, list):
            return [dict(item) for item in items if isinstance(item, dict)]
        # 兼容 code -> item 的字典形式
        return [dict(value) for value in doc.values() if isinstance(value, dict) and "pain_code" in value]
    return []


def get_guide(repo, pain_code: str | None = None) -> dict[str, Any]:
    if pain_code is not None and pain_code != "":
        _validate_pain_code(pain_code)
    doc = repo.get_guide()
    raw_items = _guide_items(doc)
    pd = load_pain_dict()
    videos = {str(v.get("bv")): v for v in repo.list_videos()}
    aggs_by_bv: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for agg in repo.list_aggregates():
        aggs_by_bv[str(agg.get("bv"))].append(agg)
    published: dict[str, dict[str, Any]] = {}
    for bv, aggs in aggs_by_bv.items():
        pub = _latest_published(aggs)
        if pub:
            published[bv] = pub
    items: list[dict[str, Any]] = []
    for raw in raw_items:
        code = raw.get("pain_code")
        if code not in PAIN_CODE_SET:
            continue
        if raw.get("status") != "published":
            continue
        if pain_code and code != pain_code:
            continue
        ev_bvs: list[dict[str, Any]] = []
        for bv, agg in sorted(published.items()):
            if any(d.get("pain_code") == code and float(d.get("mention_weighted", d.get("mention") or 0)) > 0 for d in agg.get("top_defects") or []):
                ev_bvs.append(
                    {
                        "bv": bv,
                        "title": videos.get(bv, {}).get("title", ""),
                        "batch": str(agg.get("batch")),
                    }
                )
        pdef = pd.get(code) if code in pd.codes else None
        items.append(
            {
                "pain_code": code,
                "name": raw.get("name") or (pdef.name if pdef else code),
                "weight_tier": pdef.tier if pdef else None,
                "before_purchase": list(raw.get("before_purchase") or []),
                "after_sale": list(raw.get("after_sale") or []),
                "advice": raw.get("advice") or "",
                "evidence_bvs": ev_bvs,
                "status": "published",
            }
        )
    order = {code: idx for idx, code in enumerate(pd.codes)}
    items.sort(key=lambda it: order.get(it["pain_code"], 999))
    version = doc.get("version") if isinstance(doc, dict) else None
    note = doc.get("note") if isinstance(doc, dict) else None
    return {"version": version, "note": note, "items": items, "total": len(items)}


# --------------------------------------------------------------------------- review queue
REVIEW_STATUSES = ("pending", "accepted", "modified", "dismissed", "all")


def list_review_queue(repo, batch: str | None = None, status: str = "pending") -> dict[str, Any]:
    _validate_batch(batch)
    if status not in REVIEW_STATUSES:
        raise ValidationError(f"status 必须是 {', '.join(REVIEW_STATUSES)} 之一", code="invalid_status")
    items = repo.list_review_queue(batch, status)
    return {"items": items, "total": len(items)}


def _manual_evidence(content: str, code: str, pd) -> list[dict[str, Any]]:
    hits = [hit for hit in find_keyword_hits(content, pd) if hit.code == code]
    return [
        {
            "code": code,
            "keyword": hit.keyword,
            "start": hit.start,
            "end": hit.end,
            "excerpt": make_excerpt(content, hit.start, hit.end),
        }
        for hit in hits
    ]


def _recompute_aggregate_after_review(
    repo, bv: str, batch: str, pd, guide_doc: dict[str, Any]
) -> dict[str, Any]:
    old = repo.get_aggregate(bv, batch)
    if old is None:
        raise NotFoundError(f"未找到批次聚合：{bv}/{batch}")
    current = repo.list_comments(bv, batch)
    other_batches = [str(a.get("batch")) for a in repo.list_aggregates(bv) if str(a.get("batch")) < batch]
    prev_batch = max(other_batches) if other_batches else None
    prev_rows = repo.list_comments(bv, prev_batch) if prev_batch else None
    guide_map = {item["pain_code"]: item for item in _guide_items(guide_doc) if item.get("pain_code")}
    metrics = compute_metrics(current, prev_rows, pd, guide_map)
    trend = compute_trend(prev_rows, current, pd)
    now = now_iso()
    updated = {
        **old,
        **metrics,
        "bv": bv,
        "batch": batch,
        "trend": trend,
        "publish_status": "pending_review",
        "reviewer": "",
        "published_at": "",
        "computed_at": now,
        "trend_updated_at": now,
        "model_version": RISK_MODEL_VERSION,
    }
    repo.save_aggregate(updated)
    return updated


def submit_review(repo, payload: dict[str, Any]) -> dict[str, Any]:
    action = str(payload.get("action") or "").strip().lower()
    if action not in {"accept", "override", "delete"}:
        raise ValidationError("action 必须是 accept / override / delete 之一", code="invalid_action")
    raw_rpid = payload.get("rpid")
    if raw_rpid is None or str(raw_rpid).strip() == "":
        raise ValidationError("rpid 不能为空", code="invalid_rpid")
    rpid = str(raw_rpid).strip()
    batch = payload.get("batch")
    if batch is not None and str(batch).strip() != "":
        batch = str(batch).strip()
        _validate_batch(batch)
    else:
        batch = None
    reviewer = str(payload.get("reviewer") or "admin").strip()[:60] or "admin"

    pain_code = payload.get("pain_code")
    if pain_code is not None:
        pain_code = str(pain_code).strip().upper()
    if action == "override":
        if not pain_code:
            raise ValidationError("改判必须提供 pain_code（或 NONE 表示清空）", code="missing_pain_code")
        if pain_code != "NONE" and pain_code not in PAIN_CODE_SET:
            raise ValidationError(f"未知 pain_code：{pain_code}", code="invalid_pain_code")
    else:
        pain_code = None

    candidates = repo.list_review_queue(batch, "all")
    item = next((row for row in candidates if str(row.get("rpid")) == rpid), None)
    if item is None:
        raise NotFoundError(f"复核队列中不存在 rpid={rpid}" + (f"（batch={batch}）" if batch else ""))
    if str(item.get("status")) != "pending":
        raise ConflictError(f"该复核项已处理（status={item.get('status')}），不能重复操作")
    item_batch = str(item.get("batch"))
    bv = str(item.get("bv") or "")
    if not bv:
        raise ServiceUnavailableError("复核队列行缺少 bv，无法定位评论；请成员 A 在 q:bv 中补齐。")

    pd = load_pain_dict()
    guide_doc = repo.get_guide()
    status_map = {"accept": "accepted", "override": "modified", "delete": "dismissed"}
    new_status = status_map[action]
    now = now_iso()
    updated_agg: dict[str, Any] | None = None
    resulting_codes: list[str] = list((item.get("labels") or {}).get("pain_codes") or [])
    comment: dict[str, Any] | None = None

    if action in {"override", "delete"}:
        comments = repo.list_comments(bv, item_batch)
        comment = next((c for c in comments if str(c.get("rpid")) == rpid), None)
        if comment is None:
            raise NotFoundError(f"未找到评论：{bv}/{item_batch}/{rpid}")
        if action == "override":
            resulting_codes = [] if pain_code == "NONE" else [pain_code]  # type: ignore[list-item]
        else:
            resulting_codes = []
        evidence = []
        for code in resulting_codes:
            evidence.extend(_manual_evidence(str(comment.get("content") or ""), code, pd))
        updates: dict[str, Any] = {
            "pain_codes": resulting_codes,
            "evidence": json.dumps(evidence, ensure_ascii=False, separators=(",", ":")),
            "conf": 1.0,
            "review_reasons": [],
            "label_version": "manual-v1",
        }
        if action == "override" and resulting_codes:
            updates["sentiment"] = "neg"
            updates["risk"] = round(max(pd.get(code).weight for code in resulting_codes) / 1.5, 3)
        else:
            sentiment_now = str(comment.get("sentiment") or "neutral")
            updates["risk"] = 0.4 if sentiment_now == "neg" else 0.0
        updated_comment = repo.update_comment_ai(bv, item_batch, rpid, updates)
        if updated_comment is None:
            raise NotFoundError(f"更新评论标签失败：{bv}/{item_batch}/{rpid}")
        weight = float(updated_comment.get("weight", 1.0 if not updated_comment.get("invalid") else 0.2))
        index_rows = []
        for code in resulting_codes:
            excerpt = ""
            for ev in evidence:
                if ev.get("code") == code:
                    excerpt = str(ev.get("excerpt") or "")
                    break
            index_rows.append(
                {
                    "pain_code": code,
                    "bv": bv,
                    "batch": item_batch,
                    "rpid": rpid,
                    "excerpt": excerpt[:80],
                    "conf": 1.0,
                    "score": weight,
                }
            )
        repo.replace_pain_index_for_comment(bv, item_batch, rpid, index_rows)
        updated_agg = _recompute_aggregate_after_review(repo, bv, item_batch, pd, guide_doc)

    item = {**item}
    item["status"] = new_status
    item["reviewer"] = reviewer
    item["reviewed_at"] = now
    item["resolution"] = {
        "action": action,
        "pain_code": pain_code,
        "resulting_pain_codes": resulting_codes,
    }
    if updated_agg is not None:
        item["resolution"]["publish_status"] = updated_agg.get("publish_status")
    repo.save_review_item(item)
    repo.append_review_audit(
        {
            "ts": now,
            "bv": bv,
            "batch": item_batch,
            "rpid": rpid,
            "action": action,
            "pain_code": pain_code,
            "resulting_pain_codes": resulting_codes,
            "reviewer": reviewer,
        }
    )
    # 审计数组在 demo 持久化状态中避免无限增长
    if repo.mode == "json" and hasattr(repo, "_db"):
        try:  # pragma: no cover - 仅 demo 维护
            audit = repo._db.get("review_audit")
            if isinstance(audit, list) and len(audit) > 5000:
                repo._db["review_audit"] = audit[-5000:]
        except Exception:  # noqa: BLE001
            pass

    publish_status = (
        updated_agg.get("publish_status") if updated_agg is not None else repo.get_aggregate(bv, item_batch).get("publish_status")  # type: ignore[union-attr]
    )
    return {
        "ok": True,
        "rpid": rpid,
        "batch": item_batch,
        "bv": bv,
        "action": action,
        "queue_status": new_status,
        "pain_codes": resulting_codes,
        "reviewer": reviewer,
        "reviewed_at": now,
        "recomputed": updated_agg is not None,
        "publish_status": publish_status,
        "message": "已改判并即时重算聚合（需重新发布后前端可见）"
        if updated_agg is not None
        else "已采纳 AI 标签",
    }


# --------------------------------------------------------------------------- admin: reports/publish
def admin_list_reports(repo, bv: str | None = None, status: str | None = None) -> dict[str, Any]:
    videos = {str(v.get("bv")): v for v in repo.list_videos()}
    items: list[dict[str, Any]] = []
    for agg in repo.list_aggregates(bv):
        if status and status != "all" and agg.get("publish_status") != status:
            continue
        item = dict(agg)
        item["bv"] = str(agg.get("bv"))
        video = videos.get(item["bv"], {})
        item["title"] = video.get("title", "")
        item["seed_type"] = video.get("seed_type")
        item["risk_level_key"] = risk_level_key_for(int(agg.get("risk_score") or 0))
        items.append(item)
    items.sort(key=lambda it: (str(it.get("batch") or ""), str(it.get("bv"))), reverse=True)
    return {"items": items, "total": len(items)}


def set_publish_status(repo, bv: str, batch: str, payload: dict[str, Any]) -> dict[str, Any]:
    _validate_batch(batch)
    _require_video(repo, bv)
    action = str(payload.get("action") or "").strip().lower()
    if action not in {"publish", "unpublish"}:
        raise ValidationError("action 必须是 publish / unpublish", code="invalid_action")
    agg = repo.get_aggregate(bv, batch)
    if agg is None:
        raise NotFoundError(f"未找到聚合：{bv}/{batch}")
    reviewer = str(payload.get("reviewer") or "lead").strip()[:60] or "lead"
    now = now_iso()
    updated = {**agg}
    if action == "publish":
        updated["publish_status"] = "published"
        updated["reviewer"] = reviewer
        updated["published_at"] = now
        message = "已发布；前端 /report 与 /machines 将使用该批次"
    else:
        updated["publish_status"] = "pending_review"
        updated["reviewer"] = ""
        updated["published_at"] = ""
        message = "已撤回发布；conclusion/trend 对前端隐藏"
    repo.save_aggregate(updated)
    return {
        "ok": True,
        "bv": bv,
        "batch": batch,
        "action": action,
        "publish_status": updated["publish_status"],
        "reviewer": updated.get("reviewer", ""),
        "published_at": updated.get("published_at", ""),
        "message": message,
    }


# --------------------------------------------------------------------------- admin: seed bv / machine map / trigger
def list_seed_bvs(repo) -> dict[str, Any]:
    return {"items": repo.list_seed_bvs(), "total": len(repo.list_seed_bvs())}


def add_or_update_seed(repo, payload: dict[str, Any]) -> dict[str, Any]:
    bv = str(payload.get("bv") or "").strip()
    if not BVID_RE.fullmatch(bv):
        raise ValidationError("bv 格式应为 BV1 开头 + 9 位字母数字（共 12 位）", code="invalid_bv")
    seed_type = str(payload.get("seed_type") or "").strip()
    _validate_seed_type(seed_type)
    if not seed_type:
        raise ValidationError("seed_type 必填：review / unboxing / followup", code="invalid_seed_type")
    title = payload.get("title")
    if title is not None:
        title = str(title).strip()[:200]
    else:
        video = repo.get_video(bv)
        title = video.get("title", "") if video else ""
    existing = next((s for s in repo.list_seed_bvs() if str(s.get("bv")) == bv), None)
    item = {
        "bv": bv,
        "seed_type": seed_type,
        "title": title or (existing or {}).get("title", ""),
        "enabled": bool(payload.get("enabled", True)),
    }
    saved = repo.upsert_seed(item)
    return {"ok": True, "item": saved}


def delete_seed(repo, bv: str) -> dict[str, Any]:
    if not repo.delete_seed(bv):
        raise NotFoundError(f"种子 BV 不存在：{bv}")
    return {"ok": True, "deleted": True, "bv": bv}


def list_machine_map(repo) -> dict[str, Any]:
    mapping = repo.list_machine_map()
    videos = {str(v.get("bv")): v for v in repo.list_videos()}
    bvs = sorted(set(mapping) | set(videos))
    items = [
        {
            "bv": bv,
            "title": videos.get(bv, {}).get("title", ""),
            "machine": mapping.get(bv, ""),
            "mapped": bv in mapping,
        }
        for bv in bvs
    ]
    return {"items": items, "total": len(items)}


def set_machine(repo, bv: str, payload: dict[str, Any]) -> dict[str, Any]:
    video = repo.get_video(bv)
    if video is None:
        raise NotFoundError(f"视频不存在：{bv}")
    machine = str(payload.get("machine") or "").strip()
    if not machine:
        raise ValidationError("machine 不能为空", code="invalid_machine")
    if len(machine) > 60:
        raise ValidationError("machine 过长（最多 60 字符）", code="invalid_machine")
    repo.set_machine(bv, machine)
    return {"ok": True, "bv": bv, "machine": machine}


def delete_machine(repo, bv: str) -> dict[str, Any]:
    if not repo.delete_machine(bv):
        raise NotFoundError(f"机型映射不存在：{bv}")
    return {"ok": True, "bv": bv, "deleted": True}


def trigger_batch(repo, payload: dict[str, Any]) -> dict[str, Any]:
    batch = payload.get("batch")
    if batch is None or str(batch).strip() == "":
        batch = datetime.now(tz=_TZ).strftime("%Y%m%d")
    batch = str(batch).strip()
    _validate_batch(batch)
    all_seeds = [s for s in repo.list_seed_bvs() if s.get("enabled", True)]
    seed_bvs = {str(s.get("bv")) for s in all_seeds}
    requested_bvs = payload.get("bvs")
    if requested_bvs is not None:
        if isinstance(requested_bvs, str):
            requested_bvs = [part.strip() for part in requested_bvs.split(",") if part.strip()]
        if not isinstance(requested_bvs, list):
            raise ValidationError("bvs 必须是 BV 列表", code="invalid_bvs")
        bvs = [str(item).strip() for item in requested_bvs if str(item).strip()]
        outside = [bv for bv in bvs if bv not in seed_bvs]
        if outside:
            raise ValidationError(
                f"只允许触发 seed_bv 白名单内视频；不在白名单：{', '.join(outside[:5])}",
                code="outside_whitelist",
            )
    else:
        bvs = sorted(seed_bvs)
    trigger = {
        "id": f"trg-{uuid4().hex[:10]}",
        "batch": batch,
        "bvs": bvs,
        "status": "queued",
        "requested_at": now_iso(),
        "requested_by": str(payload.get("requested_by") or "admin")[:60],
        "note": "已记录触发请求；等待成员 A 的采集/Spark 调度器消费（见交接文档）",
    }
    saved = repo.add_trigger(trigger)
    return {"ok": True, "trigger": saved, "message": trigger["note"]}


def list_triggers(repo) -> dict[str, Any]:
    items = list(reversed(repo.list_triggers()))
    return {"items": items[:50], "total": len(items)}
