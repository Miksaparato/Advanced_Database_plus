"""job4_diff：两批次带标签 Parquet → 新增/移除评论、痛点趋势 → t_agg.trend。

输出：
  diffs/{batch}/{bv}.json
  agg/{batch}/{bv}.json 追加 trend（若 job3 已生成）
  hbase_plans/{batch}/job4_agg_trend/part-00000.jsonl （只含 g:trend，不覆盖其它列）
  run_reports/{batch}_job4.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "spark" / "src"))

from pyspark.sql import functions as F  # noqa: E402

from stone_core.contracts import LABEL_VERSION, RISK_MODEL_VERSION  # noqa: E402
from stone_core.hbase_plans import agg_trend_plan  # noqa: E402
from stone_core.pain_dict import load_pain_dict  # noqa: E402
from stone_core.scoring import compute_diff, compute_trend  # noqa: E402
from stone_spark.paths import JobPaths, default_output_root, previous_batch  # noqa: E402
from stone_spark.spark_utils import (  # noqa: E402
    create_spark,
    now_iso,
    write_json,
    write_single_jsonl,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="stone job4 diff")
    parser.add_argument("--batch", required=True)
    parser.add_argument("--output-root", default=str(default_output_root()))
    parser.add_argument("--prev-batch", default="auto", help="auto | none | yyyyMMdd")
    parser.add_argument("--master", default=None)
    return parser.parse_args()


def run(args: argparse.Namespace) -> dict:
    started_wall = now_iso()
    t0 = time.time()
    pd = load_pain_dict()
    paths = JobPaths(Path("."), Path(args.output_root))
    batch = args.batch
    labeled_dir = paths.labeled_comment_batch(batch)
    if not labeled_dir.exists():
        raise SystemExit(f"[job4] labeled comment batch not found: {labeled_dir}")

    if args.prev_batch == "none":
        prev_batch = None
    elif args.prev_batch and args.prev_batch != "auto":
        prev_batch = args.prev_batch
    else:
        prev_batch = previous_batch(paths.output_root, batch)
    prev_dir = paths.labeled_comment_batch(prev_batch) if prev_batch else None
    if prev_dir is not None and not prev_dir.exists():
        raise SystemExit(f"[job4] previous batch not found: {prev_dir}")

    spark = create_spark(f"stone-job4-diff-{batch}", args.master)
    try:
        labeled = spark.read.parquet(str(labeled_dir)).cache()
        prev_df = spark.read.parquet(str(prev_dir)).cache() if prev_dir is not None else None
        bvs = sorted(row["bv"] for row in labeled.select("bv").distinct().collect())
        lines: list[str] = []
        added_total = 0
        removed_total = 0
        up_codes = 0
        for bv in bvs:
            curr = [row.asDict(recursive=True) for row in labeled.filter(F.col("bv") == bv).collect()]
            prev = (
                [row.asDict(recursive=True) for row in prev_df.filter(F.col("bv") == bv).collect()]
                if prev_df is not None
                else []
            )
            diff = compute_diff(prev, curr)
            trend = compute_trend(prev if prev_df is not None else None, curr, pd)
            added_total += diff["added_count"]
            removed_total += diff["removed_count"]
            up_codes += sum(1 for item in trend.values() if item.get("direction") == "up")
            write_json(
                paths.diff_file(batch, bv),
                {
                    "bv": bv,
                    "batch": batch,
                    "prev_batch": prev_batch,
                    "diff": diff,
                    "trend": trend,
                },
            )
            agg_file = paths.agg_file(batch, bv)
            if agg_file.exists():
                agg = json.loads(agg_file.read_text(encoding="utf-8"))
                agg["trend"] = trend
                agg["trend_updated_at"] = now_iso()
                write_json(agg_file, agg)
            plan = agg_trend_plan(bv, batch, trend)
            lines.append(json.dumps(plan, ensure_ascii=False, separators=(",", ":")))
        write_single_jsonl(lines, paths.plans_dir(batch, "job4_agg_trend"))
        report = {
            "job": "job4_diff",
            "batch": batch,
            "prev_batch": prev_batch,
            "started_at": started_wall,
            "finished_at": now_iso(),
            "duration_ms": int((time.time() - t0) * 1000),
            "videos": len(bvs),
            "added_total": added_total,
            "removed_total": removed_total,
            "up_trend_codes": up_codes,
            "outputs": {
                "diffs": str(paths.output_root / "diffs" / batch),
                "plans": str(paths.plans_dir(batch, "job4_agg_trend")),
            },
            "label_version": LABEL_VERSION,
            "risk_model_version": RISK_MODEL_VERSION,
        }
        write_json(paths.report_file("job4", batch), report)
        print(json.dumps(report, ensure_ascii=False))
        labeled.unpersist()
        if prev_df is not None:
            prev_df.unpersist()
        return report
    finally:
        spark.stop()


if __name__ == "__main__":
    run(parse_args())
