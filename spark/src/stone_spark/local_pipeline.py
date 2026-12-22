"""本地演示管线：不用 Spark / HBase，按 job1→job4 的同口径生成 demo 数据与后端 fixture。

它是给前端/接口开发与验收前回归用的参考流水线；生产/集群仍使用 spark/jobs/job*.py。
用法（仓库根目录）：
  python spark/src/stone_spark/local_pipeline.py \
      --raw-root sample_data/raw --output-root build/demo \
      --fixture backend/fixtures/demo_db.json
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SPARK_SRC = Path(__file__).resolve().parents[1]
if str(SPARK_SRC) not in sys.path:
    sys.path.insert(0, str(SPARK_SRC))

from stone_core.cleaning import clean_comments, clean_danmaku  # noqa: E402
from stone_core.config_paths import guide_path, project_root  # noqa: E402
from stone_core.contracts import LABEL_VERSION, RISK_MODEL_VERSION  # noqa: E402
from stone_core.hbase_plans import (  # noqa: E402
    agg_plan,
    agg_trend_plan,
    comment_ai_plan,
    comment_b_plan,
    danmaku_ai_plan,
    pain_index_plans,
    review_queue_plan,
)
from stone_core.labeling import label_comment, label_danmaku  # noqa: E402
from stone_core.pain_dict import load_pain_dict  # noqa: E402
from stone_core.scoring import compute_diff, compute_metrics, compute_trend, load_guide  # noqa: E402
from stone_core.shill import compute_user_shill_features  # noqa: E402
from stone_spark.paths import JobPaths, default_output_root, default_raw_root  # noqa: E402
from stone_spark.spark_utils import now_iso, write_json, write_single_jsonl  # noqa: E402


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if not path.exists():
        return items
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def read_dir_jsonl(directory: Path) -> list[dict[str, Any]]:
    if not directory.exists():
        return []
    items: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*.jsonl")):
        items.extend(read_jsonl(path))
    return items


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in rows) + ("\n" if rows else ""),
        encoding="utf-8",
    )


def fixture_labeled(record: dict[str, Any], result) -> dict[str, Any]:
    return {
        "bv": record["bv"],
        "batch": record["batch"],
        "rpid": record["rpid"],
        "parent": record.get("parent"),
        "root": record.get("root"),
        "reply_type": record.get("reply_type", "main"),
        "mid_hash": record.get("mid_hash", ""),
        "ctime": int(record.get("ctime") or 0),
        "like": int(record.get("like") or 0),
        "content": result.content,
        "location": record.get("location", ""),
        "rcount": int(record.get("rcount") or 0),
        "is_up_reply": bool(record.get("is_up_reply")),
        "sentiment": result.sentiment,
        "conf": result.conf,
        "pain_codes": list(result.pain_codes),
        "evidence": list(result.evidence),
        "is_ad": result.is_ad,
        "ad_type": result.ad_type,
        "ad_confidence": result.ad_confidence,
        "shill_score": result.shill_score,
        "shill_flag": result.shill_flag,
        "shill_suspect": result.shill_suspect,
        "risk": result.risk,
        "weight": result.weight,
        "invalid": result.invalid,
        "review_reasons": list(result.review_reasons),
        "label_version": LABEL_VERSION,
    }


def _parse_now(value: str | None) -> datetime:
    if value:
        return datetime.fromisoformat(value)
    return datetime.now().astimezone()


def run(args: argparse.Namespace) -> dict:
    t0 = time.time()
    pd = load_pain_dict()
    guide = load_guide()
    guide_doc = json.loads(guide_path().read_text(encoding="utf-8"))
    now = _parse_now(getattr(args, "now", None))
    paths = JobPaths(Path(args.raw_root), Path(args.output_root))
    pending_latest = {item.strip() for item in (args.pending_latest_bvs or "").split(",") if item.strip()}

    batches = sorted(
        p.name
        for p in paths.raw_root.joinpath("comment").iterdir()
        if p.is_dir() and any(p.glob("*.jsonl"))
    ) if paths.raw_root.joinpath("comment").exists() else []
    if not batches:
        raise SystemExit(f"no raw batches found under {paths.raw_root / 'comment'}")

    all_comments: list[dict[str, Any]] = []
    all_pain_index: list[dict[str, Any]] = []
    all_review_queue: list[dict[str, Any]] = []
    aggregates: dict[str, dict[str, dict[str, Any]]] = {}
    videos: dict[str, dict[str, Any]] = {}
    labeled_by_batch: dict[str, list[dict[str, Any]]] = {}
    raw_meta_by_batch: dict[str, list[dict[str, Any]]] = {}

    for batch in batches:
        step_t0 = time.time()
        comment_raw = read_dir_jsonl(paths.raw_comment_dir(batch))
        danmaku_raw = read_dir_jsonl(paths.raw_danmaku_dir(batch))
        meta_rows = read_jsonl(paths.raw_meta_file(batch))
        raw_meta_by_batch[batch] = meta_rows
        for meta in meta_rows:
            videos.setdefault(str(meta["bv"]), {})
            videos[str(meta["bv"])].update(
                {
                    "bv": str(meta["bv"]),
                    "aid": int(meta.get("aid") or 0),
                    "title": str(meta.get("title") or ""),
                    "desc": str(meta.get("desc") or ""),
                    "pubdate": int(meta.get("pubdate") or 0),
                    "duration": int(meta.get("duration") or 0),
                    "reply_total": int(meta.get("reply_total") or 0),
                    "seed_type": str(meta.get("seed_type") or "review"),
                }
            )
            if meta.get("owner_mid_hash"):
                videos[str(meta["bv"])]["owner_mid_hash"] = str(meta["owner_mid_hash"])

        # ---- job1 ----
        c_out = clean_comments(comment_raw, batch, pd)
        d_out = clean_danmaku(danmaku_raw, batch, pd)
        paths.ods_comment_batch(batch).mkdir(parents=True, exist_ok=True)
        write_jsonl(paths.ods_comment_batch(batch) / "part-00000.jsonl", c_out.records)
        paths.ods_danmaku_batch(batch).mkdir(parents=True, exist_ok=True)
        write_jsonl(paths.ods_danmaku_batch(batch) / "part-00000.jsonl", d_out.records)
        write_single_jsonl(
            [json.dumps(comment_b_plan(r), ensure_ascii=False, separators=(",", ":")) for r in c_out.records],
            paths.plans_dir(batch, "job1_comment_b"),
        )
        job1_report = {
            "job": "job1_clean",
            "batch": batch,
            "duration_ms": int((time.time() - step_t0) * 1000),
            "comment": {
                **c_out.stats,
                "watermark_ctime": max((int(r["ctime"]) for r in c_out.records), default=None),
            },
            "danmaku": {
                **d_out.stats,
                "watermark_progress_sec": max((int(r["progress_sec"]) for r in d_out.records), default=None),
            },
            "rule_version": LABEL_VERSION,
            "engine": "local-python-reference",
        }
        write_json(paths.report_file("job1", batch), job1_report)

        # ---- job2 ----
        step_t0 = time.time()
        shill_features = compute_user_shill_features(c_out.records)
        labeled_records: list[dict[str, Any]] = []
        results_by_key: dict[tuple[str, str], Any] = {}
        ai_lines: list[str] = []
        index_lines: list[str] = []
        queue_lines: list[str] = []
        pain_counts: dict[str, int] = {}
        for record in c_out.records:
            score = shill_features.get(record["mid_hash"], {}).get("shill_score", 0.0)
            result = label_comment(record["content"], pd, score)
            results_by_key[(record["bv"], record["rpid"])] = result
            labeled = fixture_labeled(record, result)
            labeled_records.append(labeled)
            ai_lines.append(json.dumps(comment_ai_plan(record, result), ensure_ascii=False, separators=(",", ":")))
            for plan in pain_index_plans(record, result):
                index_lines.append(json.dumps(plan, ensure_ascii=False, separators=(",", ":")))
                pain_counts[plan["row_key"].split("|")[0]] = pain_counts.get(plan["row_key"].split("|")[0], 0) + 1
            queue_plan = review_queue_plan(record, result)
            if queue_plan is not None:
                queue_lines.append(json.dumps(queue_plan, ensure_ascii=False, separators=(",", ":")))
                reasons = queue_plan["cells"]["q:reasons"].split(",")
                all_review_queue.append(
                    {
                        "batch": batch,
                        "rpid": record["rpid"],
                        "bv": record["bv"],
                        "content": result.content,
                        "labels": result.queue_labels(),
                        "conf": result.conf,
                        "status": "pending",
                        "reviewer": "",
                        "reasons": reasons,
                    }
                )
        labeled_by_batch[batch] = labeled_records
        paths.labeled_comment_batch(batch).mkdir(parents=True, exist_ok=True)
        write_jsonl(paths.labeled_comment_batch(batch) / "part-00000.jsonl", labeled_records)
        write_single_jsonl(ai_lines, paths.plans_dir(batch, "job2_comment_a"))
        write_single_jsonl(index_lines, paths.plans_dir(batch, "job2_pain_index"))
        write_single_jsonl(queue_lines, paths.plans_dir(batch, "job2_review_queue"))
        all_comments.extend(labeled_records)
        for line in index_lines:
            plan = json.loads(line)
            parts = plan["row_key"].split("|")
            all_pain_index.append(
                {
                    "pain_code": parts[0],
                    "bv": parts[2],
                    "batch": parts[3],
                    "rpid": parts[4],
                    "excerpt": plan["cells"].get("i:excerpt", ""),
                    "conf": float(plan["cells"].get("i:conf", 0)),
                    "score": float(plan["cells"].get("i:score", 1)),
                }
            )
        # 弹幕
        dm_labeled: list[dict[str, Any]] = []
        dm_plan_lines: list[str] = []
        for dm in d_out.records:
            dm_label = label_danmaku(dm["content"], pd)
            dm_labeled.append(
                {
                    **dm,
                    "sentiment": dm_label["sentiment"],
                    "pain_codes": dm_label["pain_codes"],
                    "conf": float(dm_label["conf"]),
                }
            )
            dm_plan_lines.append(
                json.dumps(
                    danmaku_ai_plan(dm, {"pain_codes": dm_label["pain_codes"], "conf": dm_label["conf"]}),
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        paths.labeled_danmaku_batch(batch).mkdir(parents=True, exist_ok=True)
        write_jsonl(paths.labeled_danmaku_batch(batch) / "part-00000.jsonl", dm_labeled)
        write_single_jsonl(dm_plan_lines, paths.plans_dir(batch, "job2_danmaku_a"))
        shill_users = sum(1 for v in shill_features.values() if v["shill_flag"])
        suspect_users = sum(1 for v in shill_features.values() if v["shill_suspect"])
        invalid_count = sum(1 for r in labeled_records if r["invalid"])
        job2_report = {
            "job": "job2_label",
            "batch": batch,
            "duration_ms": int((time.time() - step_t0) * 1000),
            "comment": {
                "input": len(c_out.records),
                "output": len(labeled_records),
                "sentiment": {
                    k: sum(1 for r in labeled_records if r["sentiment"] == k) for k in ("neg", "pos", "neutral")
                },
                "ad_count": sum(1 for r in labeled_records if r["is_ad"]),
                "shill_flagged_comments": sum(1 for r in labeled_records if r["shill_flag"]),
                "shill_users": shill_users,
                "shill_suspect_users": suspect_users,
                "invalid_comments": invalid_count,
                "low_conf_comments": sum(1 for r in labeled_records if r["conf"] < 0.6),
                "pain_index_rows": len(index_lines),
                "review_queue_rows": len(queue_lines),
                "pain_mention_counts": pain_counts,
            },
            "danmaku": {"input": len(danmaku_raw), "output": len(dm_labeled)},
            "rule_version": LABEL_VERSION,
            "engine": "local-python-reference",
        }
        write_json(paths.report_file("job2", batch), job2_report)

    # ---- job3 / job4：按批次顺序计算，保留上一批 labeled 作为基线 ----
    for idx, batch in enumerate(batches):
        prev_batch = batches[idx - 1] if idx > 0 else None
        prev_labeled = labeled_by_batch[prev_batch] if prev_batch else None
        curr_labeled = labeled_by_batch[batch]
        bvs = sorted({r["bv"] for r in curr_labeled})
        step_t0 = time.time()
        agg_lines: list[str] = []
        trend_lines: list[str] = []
        computed_at = now.isoformat(timespec="seconds")
        for bv in bvs:
            curr_rows = [r for r in curr_labeled if r["bv"] == bv]
            prev_rows = [r for r in prev_labeled if r["bv"] == bv] if prev_labeled is not None else None
            metrics = compute_metrics(curr_rows, prev_rows, pd, guide)
            agg_file = paths.agg_file(batch, bv)
            agg = {"bv": bv, "batch": batch, "computed_at": computed_at, **metrics}
            agg_lines.append(json.dumps(agg_plan(bv, batch, metrics, computed_at), ensure_ascii=False, separators=(",", ":")))
            diff = compute_diff(prev_rows or [], curr_rows)
            trend = compute_trend(prev_rows, curr_rows, pd)
            agg["trend"] = trend
            agg["trend_updated_at"] = computed_at
            write_json(agg_file, agg)
            write_json(
                paths.diff_file(batch, bv),
                {"bv": bv, "batch": batch, "prev_batch": prev_batch, "diff": diff, "trend": trend},
            )
            trend_lines.append(json.dumps(agg_trend_plan(bv, batch, trend), ensure_ascii=False, separators=(",", ":")))
            aggregates.setdefault(bv, {})[batch] = copy.deepcopy(agg)
        write_single_jsonl(agg_lines, paths.plans_dir(batch, "job3_agg"))
        write_single_jsonl(trend_lines, paths.plans_dir(batch, "job4_agg_trend"))
        write_json(
            paths.report_file("job3", batch),
            {
                "job": "job3_risk",
                "batch": batch,
                "prev_batch": prev_batch,
                "duration_ms": int((time.time() - step_t0) * 1000),
                "videos": len(bvs),
                "rows": len(curr_labeled),
                "risk_levels": {
                    level: sum(1 for bv in bvs if aggregates[bv][batch]["risk_level"] == level)
                    for level in ("高危", "中危", "低危")
                },
                "engine": "local-python-reference",
            },
        )
        write_json(
            paths.report_file("job4", batch),
            {
                "job": "job4_diff",
                "batch": batch,
                "prev_batch": prev_batch,
                "videos": len(bvs),
                "added_total": sum(
                    json.loads(paths.diff_file(batch, bv).read_text(encoding="utf-8"))["diff"]["added_count"] for bv in bvs
                ),
                "removed_total": sum(
                    json.loads(paths.diff_file(batch, bv).read_text(encoding="utf-8"))["diff"]["removed_count"] for bv in bvs
                ),
                "engine": "local-python-reference",
            },
        )

    # ---- build backend fixture（模拟组长已审核的 demo 发布态）----
    latest_batch = batches[-1]
    for bv, by_batch in aggregates.items():
        for batch, agg in by_batch.items():
            pending = batch == latest_batch and bv in pending_latest
            agg["publish_status"] = "pending_review" if pending else "published"
            agg["reviewer"] = "" if pending else "demo-seed（模拟组长复核）"
            agg["published_at"] = "" if pending else (now - timedelta(hours=2)).isoformat(timespec="seconds")
            agg["model_version"] = RISK_MODEL_VERSION

    machine_map_path = Path(args.machine_map)
    machine_map = json.loads(machine_map_path.read_text(encoding="utf-8")) if machine_map_path.exists() else {}
    seed_bvs = []
    for bv, meta in videos.items():
        seed_bvs.append(
            {
                "bv": bv,
                "seed_type": meta.get("seed_type", "review"),
                "title": meta.get("title", ""),
                "enabled": True,
            }
        )
    fixture = {
        "meta": {
            "schema_version": "1.0",
            "generated_at": now.isoformat(timespec="seconds"),
            "source": "synthetic_demo",
            "note": "Fictional demo data. Publish statuses simulate a lead-approved demo state; not real business approval.",
            "latest_batch": latest_batch,
            "batches": batches,
            "rule_version": LABEL_VERSION,
            "risk_model_version": RISK_MODEL_VERSION,
        },
        "videos": videos,
        "seed_bvs": seed_bvs,
        "machine_map": machine_map,
        "aggregates": aggregates,
        "comments": all_comments,
        "pain_index": all_pain_index,
        "review_queue": all_review_queue,
        "guide": guide_doc,
        "triggers": [],
        "review_audit": [],
    }
    fixture_path = Path(args.fixture)
    fixture_path.parent.mkdir(parents=True, exist_ok=True)
    fixture_path.write_text(json.dumps(fixture, ensure_ascii=False, indent=1), encoding="utf-8")
    summary = {
        "batches": batches,
        "videos": len(videos),
        "comments": len(all_comments),
        "pain_index": len(all_pain_index),
        "review_queue": len(all_review_queue),
        "fixture": str(fixture_path),
        "output_root": str(paths.output_root),
        "duration_ms": int((time.time() - t0) * 1000),
    }
    print(json.dumps(summary, ensure_ascii=False))
    return summary


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="stone local demo pipeline (no Spark/HBase)")
    parser.add_argument("--raw-root", default=str(default_raw_root()))
    parser.add_argument("--output-root", default=str(default_output_root()))
    parser.add_argument("--fixture", default=str(project_root() / "backend" / "fixtures" / "demo_db.json"))
    parser.add_argument("--machine-map", default=str(project_root() / "config" / "machine_map.sample.json"))
    parser.add_argument("--pending-latest-bvs", default="", help="逗号分隔：最新批次保持 pending_review 的 bv")
    parser.add_argument("--now", default=None, help="ISO 时间，便于生成可复现 fixture")
    return parser.parse_args(argv)


if __name__ == "__main__":
    run(parse_args())
